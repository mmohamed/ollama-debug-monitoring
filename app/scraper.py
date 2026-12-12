"""Scraper for the Ollama container's logs.

Reads `docker logs -f --timestamps <container>` (stdout + stderr merged),
parses the llama-server / GIN lines and feeds SQLite.

Observed formats (ollama 0.40.21, OLLAMA_DEBUG=INFO):
  stdout : [GIN] 2026-12-12 - 14:05:07 | 200 |   45.68s | 172.20.0.1 | POST "/v1/chat/completions"
  stderr : time=... level=INFO source=... msg="template selection" model=...
           slot print_timing: id 0 | task 5392 | n_gen = 102, tg = 24.99 t/s, tg_3s = 25.23 t/s
           slot print_timing: id 0 | task 5392 | prompt eval time = 12012.54 ms / 2542 tokens (...)
           slot print_timing: id 0 | task 5392 |        eval time = 32081.65 ms / 772 tokens (...)
           slot print_timing: id 0 | task 5392 |       total time = 44094.19 ms / 3314 tokens
           slot print_timing: id 0 | task 5392 | draft acceptance = 0.31032 ( 427 accepted / 1376 generated)
           slot      release: id 0 | task 5392 | stop processing: n_tokens = 219303, truncated = 0

The llama-server lines carry NO timestamp: we rely on the `--timestamps`
prefix added by the Docker daemon, present on every line.
"""
import logging
import queue
import re
import subprocess
import threading
import time
from collections import deque
from datetime import datetime
from typing import Optional

from app import config
from app.db import Database

log = logging.getLogger("scraper")

# --- regular expressions ---------------------------------------------------------

# Timestamp prefix added by `docker logs --timestamps` (RFC3339, nanoseconds)
RE_TS_PREFIX = re.compile(
    r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?)\s?"
)
RE_TS_FRAC = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})\.(\d+)([+-]\d{2}:\d{2})?$")

# [GIN] 2026-12-12 - 14:05:07 | 200 |   45.68s |      172.20.0.1 | POST     "/v1/chat/completions"
# NB: the actual date separator is "/" (verified via hex dump);
# both variants are accepted to be safe.
RE_GIN = re.compile(
    r'^\[GIN\] \d{4}[-/]\d{2}[-/]\d{2} - \d{2}:\d{2}:\d{2} \| (\d+) \| +(.+?) +\| +\S+ \| (\w+)\s+"([^"]*)"'
)
RE_DUR = re.compile(r"([\d.]+)\s*(µs|ms|s|m|h)")
DUR_UNITS = {"µs": 1e-6, "ms": 1e-3, "s": 1.0, "m": 60.0, "h": 3600.0}

# slot|srv  <component>: [id N | task N |] <rest>
RE_SLOT = re.compile(r"^(?:slot|srv)\s+([\w()]+):\s*(?:id\s+(\d+)\s*\|\s*task\s+(-?\d+)\s*\|\s*)?(.*)$")
RE_MODEL = re.compile(r'msg="template selection"\s+model=(\S+)')
# Startup banner of a llama-server process (the task counter restarts at 0)
RE_BANNER = re.compile(r"common_params_print_info: build|init_listene:")

RE_NGEN = re.compile(r"n_gen\s*=\s*(\d+),\s*tg\s*=\s*([\d.]+)\s*t/s,\s*tg_3s\s*=\s*([\d.]+)\s*t/s")
RE_PROMPT_PROG = re.compile(
    r"prompt processing, n_tokens\s*=\s*(\d+), progress\s*=\s*([\d.]+), "
    r"t\s*=\s*([\d.]+)\s*s\s*/\s*([\d.]+)\s*tokens per second"
)
RE_PROMPT_EVAL = re.compile(
    r"^\s*prompt eval time\s*=\s*([\d.]+)\s*ms\s*/\s*(\d+)\s*tokens"
    r"\s*\(\s*[\d.]+\s*ms per token,\s*([\d.]+)\s*tokens per second\)"
)
RE_EVAL = re.compile(
    r"^\s*eval time\s*=\s*([\d.]+)\s*ms\s*/\s*(\d+)\s*tokens"
    r"\s*\(\s*[\d.]+\s*ms per token,\s*([\d.]+)\s*tokens per second\)"
)
RE_TOTAL = re.compile(r"^\s*total time\s*=\s*([\d.]+)\s*ms\s*/\s*(\d+)\s*tokens")
RE_DRAFT = re.compile(r"draft acceptance\s*=\s*[\d.]+\s*\(\s*(\d+)\s*accepted\s*/\s*(\d+)\s*generated\)")
RE_STOP = re.compile(r"stop processing: n_tokens\s*=\s*(\d+), truncated\s*=\s*(\d)")

# Inference endpoints worth tracking (the rest is client polling noise)
INFERENCE_ENDPOINTS = {
    "/v1/chat/completions", "/v1/completions", "/v1/embeddings",
    "/api/chat", "/api/generate", "/api/embed", "/api/embeddings",
}


def parse_docker_ts(prefix: str) -> float:
    """Convert the RFC3339 (nanosecond) prefix of docker logs to an epoch."""
    s = prefix[:-1] + "+00:00" if prefix.endswith("Z") else prefix
    m = RE_TS_FRAC.match(s)
    if m:
        frac = (m.group(2) + "000000")[:6]
        s = f"{m.group(1)}.{frac}{m.group(3) or ''}"
    return datetime.fromisoformat(s).timestamp()


def parse_gin_duration(s: str) -> Optional[float]:
    """GIN duration ('725.922µs', '45.68s', '3m0s', ...) -> seconds."""
    total = 0.0
    found = False
    for val, unit in RE_DUR.findall(s):
        total += float(val) * DUR_UNITS[unit]
        found = True
    return total if found else None


class LogScraper:
    def __init__(self, target: str, db: Database):
        self.target = target
        self.db = db
        self._stop = threading.Event()
        self._proc: Optional[subprocess.Popen] = None

        # parsing state
        self.instance = 1
        self.model: Optional[str] = None
        self._summaries: dict[int, dict] = {}          # task_id -> partial summary
        self._awaiting: deque = deque()                # (ts, row) awaiting endpoint
        self._recent_posts: deque = deque(maxlen=64)   # (ts, path) GIN POST lines
        self._live: dict[int, dict] = {}              # task_id -> current activity
        self._req_buffer: list[dict] = []
        self._sample_buffer: list[tuple] = []
        # last "instantaneous" throughputs seen (ts, value) — for live KPIs
        self._instant_gen = None      # (ts, tg_3s, tg)
        self._instant_prompt = None   # (ts, tps)

        # stats / state
        self.lines_processed = 0
        self.last_ts = 0.0
        self.restarts = 0
        self.last_error: Optional[str] = None
        self.gin_posts_seen = 0
        self.endpoints_attributed = 0
        self._started_at = time.time()
        self._lock = threading.Lock()

    # -- lifecycle -------------------------------------------------------------------
    def stop(self):
        self._stop.set()
        proc = self._proc
        if proc is not None:
            try:
                proc.kill()
            except Exception:
                pass

    def run_forever(self):
        # The "instance" counter restarts above the persisted max: even after a
        # simultaneous scraper + llama-server restart, tasks cannot collide
        # with old rows.
        try:
            row = self.db._conn().execute(
                "SELECT COALESCE(MAX(instance), 0) AS m FROM requests"
            ).fetchone()
            self.instance = (row["m"] if row else 0) + 1
        except Exception:
            pass
        backoff = 1.0
        while not self._stop.is_set():
            self.last_error = None
            try:
                self._stream()
            except Exception:  # noqa: BLE001
                log.exception("log stream interrupted")
            if self._stop.is_set():
                break
            log.warning("restarting scrape in %.1fs", backoff)
            self._stop.wait(backoff)
            backoff = min(backoff * 2, 30.0)

    def _note(self, attr: str, ts: float, value: float, live: bool):
        """Keep the most recent value (live sample or final summary)."""
        cur = getattr(self, attr)
        if cur is None or ts >= cur[0]:
            setattr(self, attr, (ts, value, live))

    def _initial_since(self) -> str:
        ckpt = self.db.get_state("last_ts")
        if ckpt:
            try:
                return str(max(0.0, float(ckpt) - 2.0))
            except ValueError:
                pass
        return config.BACKFILL

    def _probe_model(self):
        """Best-effort: name(s) of loaded model(s) via `docker exec <target> ollama ps`.

        The logs only mention the model when a model is loaded (which may
        never happen again if KEEP_ALIVE is long); so we probe the container
        API at the start of every stream.
        """
        try:
            out = subprocess.run(
                ["docker", "exec", self.target, "ollama", "ps"],
                capture_output=True, text=True, timeout=15,
            )
            names = [line.split()[0] for line in out.stdout.splitlines()[1:] if line.strip()]
            if names:
                self.model = ", ".join(names)
                log.info("loaded model(s): %s", self.model)
        except Exception:
            pass  # silent: the model will be discovered from the logs if possible

    def _stream(self):
        since = self._initial_since()
        self._probe_model()
        cmd = ["docker", "logs", "-f", "--timestamps", "--since", since, self.target]
        self.restarts += 1
        log.info("starting: %s", " ".join(cmd))
        proc = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, bufsize=1, errors="replace",
        )
        self._proc = proc
        q: queue.Queue = queue.Queue(maxsize=20000)

        def reader(pipe):
            try:
                for line in pipe:
                    q.put(line.rstrip("\n"))
            except (ValueError, OSError):
                pass

        threads = [threading.Thread(target=reader, args=(p,), daemon=True)
                   for p in (proc.stdout, proc.stderr)]
        for t in threads:
            t.start()

        try:
            self._consume(q, proc)
        finally:
            self._proc = None
            for t in threads:
                t.join(timeout=2.0)
            self._flush()

    def _consume(self, q: queue.Queue, proc: subprocess.Popen):
        last_flush = time.time()
        last_purge = time.time()
        while not self._stop.is_set():
            try:
                line = q.get(timeout=0.5)
            except queue.Empty:
                line = None
            if line is not None:
                self.lines_processed += 1
                self._handle_line(line)
            now = time.time()
            if (now - last_flush >= config.FLUSH_INTERVAL
                    or len(self._req_buffer) >= config.FLUSH_BATCH):
                self._flush()
                last_flush = now
            if now - last_purge >= config.PURGE_INTERVAL:
                self._purge()
                last_purge = now
            if proc.poll() is not None and q.empty():
                break
        self._flush()

    # -- parsing --------------------------------------------------------------------------
    def _handle_line(self, line: str):
        if not line:
            return
        if line.startswith(("docker: ", "Error response", "Error: ", "Cannot connect")):
            self.last_error = line
            return

        ts = time.time()
        rest = line
        m = RE_TS_PREFIX.match(line)
        if m:
            try:
                ts = parse_docker_ts(m.group(1))
            except ValueError:
                pass
            rest = line[m.end():]
        if ts > self.last_ts:
            self.last_ts = ts

        if rest.startswith("[GIN]"):
            self._handle_gin(ts, rest)
            return

        m = RE_MODEL.search(rest)
        if m:
            self.model = m.group(1)
            return

        if RE_BANNER.search(rest):
            # new llama-server process: the task counter restarts at 0
            with self._lock:
                self.instance += 1
                self._summaries.clear()
                self._live.clear()
            log.info("llama-server banner detected, instance=%d", self.instance)
            return

        m = RE_SLOT.match(rest)
        if m:
            self._handle_slot(m.group(1), m.group(2), m.group(3), m.group(4), ts)

    def _handle_gin(self, ts: float, rest: str):
        m = RE_GIN.match(rest)
        if not m:
            return
        method, path = m.group(3), m.group(4)
        if method == "POST" and path in INFERENCE_ENDPOINTS:
            self.gin_posts_seen += 1
            self._recent_posts.append((ts, path))

    def _handle_slot(self, comp: str, slot: Optional[str], task: Optional[str],
                     tail: str, ts: float):
        task_id = int(task) if task is not None and int(task) >= 0 else None
        slot_id = int(slot) if slot is not None else None

        if comp == "print_timing":
            self._handle_print_timing(tail, ts, task_id)
        elif comp == "release":
            m = RE_STOP.search(tail)
            if m and task_id is not None:
                self._finalize(task_id, slot_id, ts, truncated=int(m.group(2)))
        elif comp == "launch_slot_":
            if task_id is not None and "processing task" in tail:
                self._live[task_id] = {"ts": ts, "phase": "prompt", "slot": slot_id}
        elif comp == "update_slots":
            # safety net: all slots idle => no task in flight anymore
            for tid in list(self._summaries.keys()):
                self._finalize(tid, None, ts, truncated=0)

    def _handle_print_timing(self, tail: str, ts: float, task_id: Optional[int]):
        m = RE_NGEN.search(tail)
        if m:
            n_gen, tg, tg_3s = int(m.group(1)), float(m.group(2)), float(m.group(3))
            self._note("_instant_gen", ts, tg_3s, live=True)
            if task_id is not None:
                self._sample_buffer.append((ts, self.instance, task_id, n_gen, tg, tg_3s))
                self._live[task_id] = {"ts": ts, "phase": "gen", "n_gen": n_gen,
                                       "tg": tg, "tg_3s": tg_3s}
            return

        m = RE_PROMPT_PROG.search(tail)
        if m:
            self._note("_instant_prompt", ts, float(m.group(4)), live=True)
            if task_id is not None:
                live = self._live.setdefault(task_id, {"ts": ts, "slot": None})
                live.update(ts=ts, phase="prompt", n_tokens=int(m.group(1)),
                            progress=float(m.group(2)))
            return

        if task_id is None:
            return
        summary = self._summaries.setdefault(task_id, {})
        m = RE_PROMPT_EVAL.match(tail)
        if m:
            summary["prompt_ms"] = float(m.group(1))
            summary["prompt_tokens"] = int(m.group(2))
            self._note("_instant_prompt", ts, float(m.group(3)), live=False)
            return
        m = RE_EVAL.match(tail)
        if m:
            summary["gen_ms"] = float(m.group(1))
            summary["gen_tokens"] = int(m.group(2))
            self._note("_instant_gen", ts, float(m.group(3)), live=False)
            return
        m = RE_TOTAL.match(tail)
        if m:
            summary["total_ms"] = float(m.group(1))
            summary["total_tokens"] = int(m.group(2))
            return
        m = RE_DRAFT.search(tail)
        if m:
            summary["draft_accepted"] = int(m.group(1))
            summary["draft_generated"] = int(m.group(2))

    # -- finalization ----------------------------------------------------------------------
    def _finalize(self, task_id: int, slot_id: Optional[int], ts: float,
                  truncated: int = 0):
        summary = self._summaries.pop(task_id, None)
        if summary is None:
            return
        total_ms = summary.get("total_ms")
        row = {
            "ts_start": ts - (total_ms / 1000.0 if total_ms else 0.0),
            "ts_end": ts,
            "instance": self.instance,
            "task_id": task_id,
            "slot_id": slot_id,
            "endpoint": None,  # attributed retroactively from the GIN POST line
            "model": self.model,
            "prompt_tokens": summary.get("prompt_tokens", 0),
            "generated_tokens": summary.get("gen_tokens", 0),
            "total_tokens": summary.get("total_tokens", 0),
            "prompt_ms": summary.get("prompt_ms"),
            "gen_ms": summary.get("gen_ms"),
            "total_ms": total_ms,
            "prompt_tps": self._tps(summary.get("prompt_tokens"), summary.get("prompt_ms")),
            "gen_tps": self._tps(summary.get("gen_tokens"), summary.get("gen_ms")),
            "draft_accepted": summary.get("draft_accepted"),
            "draft_generated": summary.get("draft_generated"),
            "truncated": truncated,
        }
        # The row waits in _awaiting until attribution (or grace-period expiry)
        # before being inserted into the DB: the matching GIN POST line arrives
        # ~1 s after the `release` line.
        self._awaiting.append((ts, row))
        self._live.pop(task_id, None)

    @staticmethod
    def _tps(tokens: Optional[int], ms: Optional[float]) -> Optional[float]:
        if tokens and ms:
            return tokens / (ms / 1000.0)
        return None

    def _attribute_pending(self):
        # Attribute endpoints from the GIN history while rows are pending: this
        # also covers the case where the GIN line (stdout) is read before the
        # `release` line (stderr), reordering the queue.
        if not self._awaiting:
            return
        posts = list(self._recent_posts)
        used: set[int] = set()
        remaining: deque = deque()
        for p_ts, row in self._awaiting:
            best_i, best_dt = None, 15.0
            for i, (g_ts, path) in enumerate(posts):
                if i in used:
                    continue
                dt = abs(g_ts - row["ts_end"])
                if dt < best_dt:
                    best_i, best_dt = i, dt
            if best_i is not None:
                if row.get("endpoint") is None:
                    row["endpoint"] = posts[best_i][1]
                    self.endpoints_attributed += 1
                used.add(best_i)
            # the row stays in _awaiting until the grace period expires
            remaining.append((p_ts, row))
        self._awaiting = remaining

    # -- persistence ----------------------------------------------------------------------------
    def _flush(self):
        self._attribute_pending()
        # Release rows whose grace period has expired (attributed or not) for DB
        # insertion. The order of release lines may be swapped between
        # stdout/stderr: filter without assuming any ordering.
        grace = time.time() - config.ENDPOINT_GRACE
        reqs: list[dict] = []
        remaining: deque = deque()
        for p_ts, row in self._awaiting:
            if p_ts <= grace:
                reqs.append(row)
            else:
                remaining.append((p_ts, row))
        self._awaiting = remaining
        samples, self._sample_buffer = self._sample_buffer, []
        try:
            self.db.insert_requests(reqs)
            self.db.insert_samples(samples)
            if self.last_ts:
                self.db.set_state("last_ts", f"{self.last_ts:.6f}")
        except Exception:
            log.exception("SQLite flush failed")
        self._prune_live()

    def _purge(self):
        try:
            res = self.db.purge()
            if res["gen_samples_deleted"] or res["requests_deleted"]:
                log.info("purge: %s", res)
        except Exception:
            log.exception("purge failed")

    def _prune_live(self):
        cutoff = time.time() - 120
        for task_id in [t for t, v in self._live.items() if v.get("ts", 0) < cutoff]:
            self._live.pop(task_id, None)

    # -- state exposed to the API ---------------------------------------------------------------------
    def status(self) -> dict:
        return {
            "target": self.target,
            "running": self._proc is not None,
            "lines_processed": self.lines_processed,
            "last_ts": self.last_ts,
            "restarts": self.restarts,
            "model": self.model,
            "instance": self.instance,
            "active_tasks": len(self._live),
            "error": self.last_error,
            "gin_posts_seen": self.gin_posts_seen,
            "endpoints_attributed": self.endpoints_attributed,
            "awaiting": len(self._awaiting),
            "uptime_s": round(time.time() - self._started_at, 1),
        }

    def live(self) -> list[dict]:
        out = []
        for task_id, info in sorted(self._live.items(),
                                    key=lambda kv: kv[1].get("ts", 0)):
            out.append({"task_id": task_id, **info,
                        "age_s": round(time.time() - info.get("ts", 0), 1)})
        return out

    def instant(self) -> dict:
        """Last throughputs seen. `gen`: 3 s sliding window during generation,
        otherwise the t/s of the last completed request; `prompt`: progress
        during prompt evaluation, otherwise the t/s of the last request."""
        def pack(t):
            if t is None:
                return {"tps": None, "ts": None, "live": False}
            return {"tps": t[1], "ts": t[0], "live": t[2]}
        return {"gen": pack(self._instant_gen), "prompt": pack(self._instant_prompt)}