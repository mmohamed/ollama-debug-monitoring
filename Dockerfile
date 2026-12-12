# Docker CLI (static binary): needed for `docker logs -f`.
# Copied from the official docker:cli image (multi-stage) rather than
# downloaded from download.docker.com (build networks are sometimes restricted).
FROM docker:cli AS dockercli

FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app

COPY --from=dockercli /usr/local/bin/docker /usr/local/bin/docker
RUN docker --version

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app/ app/

ENV PORT=8090 \
    DB_PATH=/data/monitor.db \
    TARGET_CONTAINER=ollama \
    BACKFILL=168h \
    GEN_SAMPLES_RETENTION_DAYS=7 \
    REQUESTS_RETENTION_DAYS=90

EXPOSE 8090
VOLUME /data

CMD ["python", "-m", "app.main"]