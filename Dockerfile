# openfi — read-only finance aggregator REST service
FROM python:3.12-slim

WORKDIR /app

# Install deps first for better layer caching.
COPY pyproject.toml requirements.txt README.md ./
COPY openfi ./openfi
COPY core ./core
COPY storage ./storage
COPY sync ./sync
COPY connectors ./connectors

RUN pip install --no-cache-dir -e ".[api]"

# Data (finance.db) lives on a mounted volume; keep it out of the image.
ENV OPENFI_DB_PATH=/data/finance.db \
    OPENFI_API_HOST=0.0.0.0 \
    OPENFI_API_PORT=8000
VOLUME /data
EXPOSE 8000

# Provide connector credentials via env / an env-file, and OPENFI_API_KEYS to lock
# down the API. Runs the REST service; use `docker run ... openfi sync` for a sync.
CMD ["openfi", "serve"]
