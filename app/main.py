"""FastAPI application: JSON API + single-page dashboard.

Run with: uvicorn app.main:app --host 0.0.0.0 --port 8090
          (or python -m app.main)
"""
import logging
import os
import threading
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, Query
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app import config
from app.db import Database
from app.scraper import LogScraper

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
log = logging.getLogger("monitor")

db = Database(config.DB_PATH)
scraper = LogScraper(config.TARGET_CONTAINER, db)


@asynccontextmanager
async def lifespan(app: FastAPI):
    t = threading.Thread(target=scraper.run_forever, daemon=True, name="scraper")
    t.start()
    log.info("scraper started for container %r (db=%s)",
             config.TARGET_CONTAINER, config.DB_PATH)
    yield
    scraper.stop()


app = FastAPI(title="Ollama Debug Monitor", lifespan=lifespan)

STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/")
def index():
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))


@app.get("/api/requests")
def api_requests(since: Optional[float] = None, limit: int = Query(1000, ge=1, le=10000)):
    items = db.list_requests(since=since, limit=limit)
    return {"items": items, "count": len(items)}


@app.get("/api/stats")
def api_stats():
    return db.stats()


@app.get("/api/samples")
def api_samples(since: Optional[float] = None, limit: int = Query(5000, ge=1, le=50000)):
    items = db.list_samples(since=since, limit=limit)
    return {"items": items, "count": len(items)}


@app.get("/api/live")
def api_live():
    return {"items": scraper.live(), "instant": scraper.instant()}


@app.get("/api/health")
def api_health():
    return {"ok": True, "scraper": scraper.status()}


@app.get("/api/config")
def api_config():
    return {
        "price_input_mtok": config.PRICE_INPUT_MTOK,
        "price_output_mtok": config.PRICE_OUTPUT_MTOK,
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=config.PORT)