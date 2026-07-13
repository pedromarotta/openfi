"""FastAPI application factory.

`create_app()` loads connectors (bundled + plugins), wires settings onto app
state, mounts the routes, and enables CORS if configured. Interactive docs are at
`/docs` (Swagger) and `/redoc`; the OpenAPI schema at `/openapi.json`.
"""

from __future__ import annotations

import logging

from fastapi import FastAPI

from .. import __version__, service
from ..settings import ServiceSettings, load_service_settings
from .routes import router

log = logging.getLogger("open_finance_arg.api")

DESCRIPTION = (
    "Local, read-only personal-finance aggregator. Apps read normalized "
    "accounts, transactions and holdings that connectors sync into a local "
    "SQLite store. Read-only by construction."
)


def create_app(settings: ServiceSettings | None = None) -> FastAPI:
    settings = settings or load_service_settings()
    service.ensure_connectors_loaded()

    if not settings.auth_enabled:
        log.warning(
            "OPEN_FINANCE_ARG_API_KEYS is not set — the API is running in OPEN mode with NO "
            "authentication. Set OPEN_FINANCE_ARG_API_KEYS before exposing it beyond localhost."
        )

    app = FastAPI(title="open-finance-arg", version=__version__, description=DESCRIPTION)
    app.state.settings = settings

    if settings.cors_origins:
        from fastapi.middleware.cors import CORSMiddleware

        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(settings.cors_origins),
            allow_methods=["GET", "POST"],
            allow_headers=["Authorization", "X-API-Key", "Content-Type"],
        )

    app.include_router(router)
    return app
