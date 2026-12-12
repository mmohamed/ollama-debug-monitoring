# Ollama Debug Monitor

A tiny containerized app that continuously scrapes the debug logs of an
[Ollama](https://ollama.com) container, extracts token consumption and
generation throughput, stores them in SQLite, and serves a real-time dashboard.

![Ollama Debug Monitor dashboard](docs/screenshot.jpeg)

```
┌──────────────────────────── ollama-monitor container ────────────────────────────┐
│  "scraper" thread                          main thread (uvicorn/FastAPI)      │
│  docker logs -f --timestamps <ollama> ──►   GET /api/requests  GET /api/stats  │
│  regex parsing (stdout + stderr)             GET /api/samples   GET /api/live   │
│  SQLite WAL (batched writes)           ◄──   GET /              (static SPA)    │
└──────────────────────────────────────────────────────────────────────────────────┘
```

## Features

- **Zero-instrumentation monitoring**: no changes to Ollama, no sidecar — just
  its debug logs (requires `OLLAMA_DEBUG=INFO`).
- **Per-request metrics**: prompt / generated / total tokens, prompt-eval and
  generation throughput (t/s), durations, speculative-decoding acceptance,
  truncation flag, endpoint attribution.
- **Live KPIs**: instantaneous generation and prompt-eval throughput (3 s
  sliding window during generation / prompt evaluation).
- **Dashboard**: 8 KPI widgets, 4 charts (throughput scatter, stacked tokens,
  prompt-size histogram, live throughput), recent-requests table, period
  selector, 5 s auto-refresh. English UI with a one-click switch to French.
- **Estimated cost widget** with configurable $/1M-token pricing (env vars +
  live override from the browser).
- **Resilient scraping**: survives Ollama restarts and log-stream hiccups
  (exponential backoff), resumes from a persisted checkpoint — no mass
  duplicates after a restart.
- **Single container**, vanilla JS + Chart.js frontend (vendored, no CDN at
  runtime, no build step).

## Quick start

Prerequisite: the Ollama container must run with `OLLAMA_DEBUG=INFO` so that
llama-server emits the `slot print_timing` / `slot release` lines this app
parses.

```bash
docker compose up -d --build
# dashboard: http://localhost:8090
```

The compose file mounts `/var/run/docker.sock` read-only and exposes port
8090. Point `TARGET_CONTAINER` at any Ollama container on the same Docker
host (add the monitor to the same network, or use `network_mode` / a shared
socket as appropriate).

## Prebuilt image

Every push to `main` and every `v*` tag builds the image and pushes it to the
GitHub Container Registry (see [.github/workflows/build-image.yml](.github/workflows/build-image.yml)):

```bash
docker pull ghcr.io/mmohamed/ollama-debug-monitoring:latest

docker run -d --name ollama-monitor \
  --restart unless-stopped \
  -p 8090:8090 \
  -v /var/run/docker.sock:/var/run/docker.sock:ro \
  -v ollama-monitor-data:/data \
  ghcr.io/mmohamed/ollama-debug-monitoring:latest
```

Replace `mmohamed` with your GitHub owner when forking. Image tags: `latest`
(default branch), `main`, the git tag (e.g. `v0.1.0`) and the commit SHA.

## Configuration

Environment variables (see `docker-compose.yml`):

| Variable                    | Default          | Purpose                                        |
|-----------------------------|------------------|--------------------------------------------------|
| `TARGET_CONTAINER`          | `ollama`         | container whose logs are scraped                  |
| `DB_PATH`                   | `/data/monitor.db` | SQLite file                                    |
| `BACKFILL`                  | `168h`           | catch-up window on first start (no checkpoint)   |
| `GEN_SAMPLES_RETENTION_DAYS`| `7`              | retention of throughput samples                   |
| `REQUESTS_RETENTION_DAYS`   | `90`             | retention of request rows                         |
| `PRICE_INPUT_MTOK`          | `0.15`           | input pricing ($/1M tokens) for cost estimate     |
| `PRICE_OUTPUT_MTOK`         | `0.60`           | output pricing ($/1M tokens) for cost estimate    |
| `PORT`                      | `8090`           | HTTP port                                        |

## The dashboard

- **KPI row** (period-aware): requests, prompt tokens, generated tokens,
  estimated cost, instantaneous & average generation throughput, instantaneous
  & average prompt-eval throughput.
- **Charts**: generation throughput per request (scatter), tokens per request
  (stacked bars), prompt-size distribution (histogram), live throughput over
  the last 15 minutes (one line per in-flight task).
- **Table**: last 25 completed requests.
- **Header**: period selector (1 h / 6 h / 24 h / 7 d / all), manual refresh,
  ⚙ pricing popover (persisted in `localStorage`), EN/FR language toggle.

## How it works

Three families of log lines are parsed (Ollama 0.40.21, `OLLAMA_DEBUG=INFO`):

1. **stdout — GIN access log**:
   `[GIN] 2026-12-12 - 14:05:07 | 200 | 45.68s | <ip> | POST "/v1/chat/completions"`
   → per-request end timestamp, duration, endpoint. ⚠️ The date separator is
   actually `/` (verified via hex dump); the parser accepts both `-` and `/`.
2. **stderr — Ollama server** (logfmt): lifecycle events; used to discover the
   loaded model (`msg="template selection" model=...`).
3. **stderr — llama-server**: `slot print_timing: id N | task N | ...`
   → **no timestamps at all** (the binary runs with `--no-log-timestamps`):
   periodic generation-throughput samples (`n_gen`, `tg`, `tg_3s`), prompt
   evaluation progress, and an end-of-task summary block (`prompt eval time`,
   `eval time`, `total time`, `draft acceptance`, `stop processing`).

Key design points:

- **Timestamps**: llama-server lines carry none, so the scraper relies on the
  `--timestamps` prefix the Docker daemon adds to **every** line, and groups
  lines by `task`. A request's `ts_end` is the GIN line timestamp;
  `ts_start = ts_end - total_ms`.
- **Endpoint attribution**: the GIN POST line arrives ~1 s *after* the
  `release` line, and stdout/stderr ordering can swap. Finalized requests wait
  in a short grace period (`ENDPOINT_GRACE`, default 5 s) and get their
  endpoint attributed retroactively from the GIN history before DB insertion.
- **Restart safety**: a llama-server restart resets the task counter to 0; the
  scraper detects boot banners and bumps an internal *instance* number so rows
  never collide. On scraper restart, reading resumes from the persisted
  `last_ts` checkpoint via `docker logs --since`.

## SQLite schema

- `requests` — one row per completed task (ts_start/ts_end, instance, task_id,
  slot, endpoint, model, prompt/generated/total tokens, ms and t/s for prompt
  and generation, draft acceptance, truncated).
- `gen_samples` — periodic throughput samples (`n_gen`, `tg`, `tg_3s`),
  purged after `GEN_SAMPLES_RETENTION_DAYS`.
- `scraper_state` — read checkpoint (`last_ts`) for clean restarts.

WAL mode, batched writes, hourly purge.

## API

| Route              | Purpose                                            |
|--------------------|----------------------------------------------------|
| `GET /api/requests`| completed requests (filters: `since`, `limit`)     |
| `GET /api/stats`   | aggregates (totals, weighted average t/s)           |
| `GET /api/samples` | throughput samples (live chart)                     |
| `GET /api/live`    | in-flight tasks + instantaneous throughputs         |
| `GET /api/health`  | scraper status (lines, model, errors)              |
| `GET /api/config`  | reference pricing for the cost estimate             |
| `GET /`             | SPA (vanilla JS + vendored Chart.js)              |

**Estimated cost** = `prompt tokens / 1M × input price + generated tokens / 1M
× output price`. Defaults come from the environment; they can be overridden
live via the ⚙ popover (stored in the browser). A local Ollama service really
costs $0 — treat this widget as an "equivalent cloud-API price" reference.

## Known limitations

- llama-server lines carry no timestamp: timing comes from the Docker daemon
  prefix (± a few ms).
- With `OLLAMA_MAX_LOADED_MODELS > 1`, two llama-server processes may
  interleave their task counters; grouping by `task` stays correct, but the
  *instance* counter (restart detection via boot banners) is a heuristic.
- Requests aborted before a response (client disconnect) may end up with a
  NULL endpoint.

## Development

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
TARGET_CONTAINER=ollama DB_PATH=/tmp/monitor.db .venv/bin/python -m app.main
# dashboard: http://localhost:8090
```

Static assets under `app/static/` are baked into the image: after editing
them, rebuild with `docker compose up -d --build --force-recreate`.

## License

MIT — see [LICENSE](LICENSE).