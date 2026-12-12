"""SQLite access (WAL mode). One connection per thread; batched writes from the scraper."""
import sqlite3
import threading
import time
from typing import Any, Optional

from app import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS requests (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    ts_start         REAL NOT NULL,
    ts_end           REAL NOT NULL,
    instance          INTEGER NOT NULL DEFAULT 1,
    task_id          INTEGER NOT NULL,
    slot_id          INTEGER,
    endpoint          TEXT,
    model             TEXT,
    prompt_tokens     INTEGER NOT NULL DEFAULT 0,
    generated_tokens  INTEGER NOT NULL DEFAULT 0,
    total_tokens      INTEGER NOT NULL DEFAULT 0,
    prompt_ms         REAL,
    gen_ms            REAL,
    total_ms          REAL,
    prompt_tps        REAL,
    gen_tps           REAL,
    draft_accepted    INTEGER,
    draft_generated   INTEGER,
    truncated         INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_requests_ts_end ON requests(ts_end);
CREATE INDEX IF NOT EXISTS idx_requests_inst_task ON requests(instance, task_id);

CREATE TABLE IF NOT EXISTS gen_samples (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    ts       REAL NOT NULL,
    instance INTEGER NOT NULL DEFAULT 1,
    task_id  INTEGER NOT NULL,
    n_gen    INTEGER,
    tg       REAL,
    tg_3s    REAL
);
CREATE INDEX IF NOT EXISTS idx_gen_samples_ts ON gen_samples(ts);

CREATE TABLE IF NOT EXISTS scraper_state (
    key   TEXT PRIMARY KEY,
    value TEXT
);
"""


class Database:
    def __init__(self, path: str):
        self.path = path
        self._local = threading.local()
        self._write_lock = threading.Lock()
        conn = self._conn()
        conn.executescript(SCHEMA)
        conn.commit()

    def _conn(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(self.path, timeout=30.0)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            self._local.conn = conn
        return conn

    # -- writes ----------------------------------------------------------------
    def insert_requests(self, rows: list[dict[str, Any]]) -> None:
        if not rows:
            return
        cols = [
            "ts_start", "ts_end", "instance", "task_id", "slot_id", "endpoint",
            "model", "prompt_tokens", "generated_tokens", "total_tokens",
            "prompt_ms", "gen_ms", "total_ms", "prompt_tps", "gen_tps",
            "draft_accepted", "draft_generated", "truncated",
        ]
        # Plain insert: duplicates can only occur if the checkpoint rewinds
        # (rare, and harmless for the dashboard).
        sql = (
            f"INSERT INTO requests ({','.join(cols)}) "
            f"VALUES ({','.join('?' * len(cols))})"
        )
        with self._write_lock:
            conn = self._conn()
            conn.executemany(sql, [tuple(r.get(c) for c in cols) for r in rows])
            conn.commit()

    def insert_samples(self, rows: list[tuple]) -> None:
        if not rows:
            return
        with self._write_lock:
            conn = self._conn()
            conn.executemany(
                "INSERT INTO gen_samples (ts, instance, task_id, n_gen, tg, tg_3s) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                rows,
            )
            conn.commit()

    def set_state(self, key: str, value: str) -> None:
        with self._write_lock:
            conn = self._conn()
            conn.execute(
                "INSERT INTO scraper_state (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, value),
            )
            conn.commit()

    def get_state(self, key: str) -> Optional[str]:
        row = self._conn().execute(
            "SELECT value FROM scraper_state WHERE key=?", (key,)
        ).fetchone()
        return row["value"] if row else None

    # -- reads --------------------------------------------------------------------
    def list_requests(self, since: Optional[float] = None, limit: int = 1000) -> list[dict]:
        sql = "SELECT * FROM requests"
        args: list[Any] = []
        if since is not None:
            sql += " WHERE ts_end >= ?"
            args.append(since)
        sql += " ORDER BY ts_end DESC LIMIT ?"
        args.append(min(limit, 10000))
        rows = self._conn().execute(sql, args).fetchall()
        return [dict(r) for r in rows]

    def list_samples(self, since: Optional[float] = None, limit: int = 5000) -> list[dict]:
        sql = "SELECT * FROM gen_samples"
        args: list[Any] = []
        if since is not None:
            sql += " WHERE ts >= ?"
            args.append(since)
        sql += " ORDER BY ts ASC LIMIT ?"
        args.append(min(limit, 50000))
        rows = self._conn().execute(sql, args).fetchall()
        return [dict(r) for r in rows]

    def stats(self) -> dict:
        conn = self._conn()
        row = conn.execute(
            """
            SELECT COUNT(*)                         AS n,
                   COALESCE(SUM(prompt_tokens), 0)    AS prompt_tokens,
                   COALESCE(SUM(generated_tokens), 0) AS generated_tokens,
                   COALESCE(SUM(total_tokens), 0)     AS total_tokens,
                   COALESCE(SUM(prompt_ms), 0)        AS prompt_ms,
                   COALESCE(SUM(gen_ms), 0)          AS gen_ms,
                   COALESCE(SUM(total_ms), 0)        AS total_ms,
                   MIN(ts_start) AS first_ts,
                   MAX(ts_end)   AS last_ts
            FROM requests
            """
        ).fetchone()
        samples = conn.execute("SELECT COUNT(*) AS n FROM gen_samples").fetchone()["n"]
        d = dict(row)
        # weighted throughputs (true average: tokens / seconds)
        d["avg_gen_tps"] = (
            d["generated_tokens"] / (d["gen_ms"] / 1000.0) if d["gen_ms"] else None
        )
        d["avg_prompt_tps"] = (
            d["prompt_tokens"] / (d["prompt_ms"] / 1000.0) if d["prompt_ms"] else None
        )
        d["gen_samples"] = samples
        return d

    # -- purge -------------------------------------------------------------------------
    def purge(self) -> dict:
        now = time.time()
        with self._write_lock:
            conn = self._conn()
            s_cut = now - config.GEN_SAMPLES_RETENTION_DAYS * 86400
            r_cut = now - config.REQUESTS_RETENTION_DAYS * 86400
            ns = conn.execute("DELETE FROM gen_samples WHERE ts < ?", (s_cut,)).rowcount
            nr = conn.execute("DELETE FROM requests WHERE ts_end < ?", (r_cut,)).rowcount
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            conn.commit()
        return {"gen_samples_deleted": ns, "requests_deleted": nr}