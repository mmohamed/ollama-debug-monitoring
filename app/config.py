"""Application configuration (environment variables)."""
import os


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


# Docker container whose logs are scraped
TARGET_CONTAINER = os.environ.get("TARGET_CONTAINER", "ollama")

# SQLite database file
DB_PATH = os.environ.get("DB_PATH", "/data/monitor.db")

# HTTP port
PORT = _int("PORT", 8090)

# Retention (days)
GEN_SAMPLES_RETENTION_DAYS = _int("GEN_SAMPLES_RETENTION_DAYS", 7)
REQUESTS_RETENTION_DAYS = _int("REQUESTS_RETENTION_DAYS", 90)

# Backfill window on first start (when no checkpoint exists)
BACKFILL = os.environ.get("BACKFILL", "168h")  # 7 days by default

# Purge frequency (seconds)
PURGE_INTERVAL = _int("PURGE_INTERVAL", 3600)

# SQLite flush interval (seconds) / row batch threshold
FLUSH_INTERVAL = _int("FLUSH_INTERVAL", 2)
FLUSH_BATCH = _int("FLUSH_BATCH", 200)

# Grace period (s) before a finalized request is inserted into the DB, giving
# time to attribute its endpoint from the GIN POST line (arrives ~1 s later).
ENDPOINT_GRACE = _int("ENDPOINT_GRACE", 5)


def _float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


# Pricing for the estimated cost ($ per million tokens) — "cloud API" reference
# prices; a local Ollama service actually costs $0. Adjustable live via the ⚙
# popover on the dashboard.
PRICE_INPUT_MTOK = _float("PRICE_INPUT_MTOK", 0.15)
PRICE_OUTPUT_MTOK = _float("PRICE_OUTPUT_MTOK", 0.60)