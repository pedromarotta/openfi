# open-finance-arg — read-only finance aggregator REST service
FROM python:3.12-slim

WORKDIR /app

# Install deps first for better layer caching.
COPY pyproject.toml requirements.txt README.md ./
COPY open_finance_arg ./open_finance_arg
COPY core ./core
COPY storage ./storage
COPY sync ./sync
COPY connectors ./connectors

RUN pip install --no-cache-dir -e ".[api]"

# Data (finance.db) lives on a mounted volume; keep it out of the image.
ENV OPEN_FINANCE_ARG_DB_PATH=/data/finance.db \
    OPEN_FINANCE_ARG_API_HOST=0.0.0.0 \
    OPEN_FINANCE_ARG_API_PORT=8000
VOLUME /data
EXPOSE 8000

# Provide connector credentials via env / an env-file, and OPEN_FINANCE_ARG_API_KEYS to lock
# down the API. Runs the REST service; use `docker run ... open-finance-arg sync` for a sync.
CMD ["open-finance-arg", "serve"]
