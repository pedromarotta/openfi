"""FastAPI application factory.

`create_app()` loads connectors (bundled + plugins), wires settings onto app
state, mounts the routes (and the dashboard at `/`), and enables CORS if configured. Interactive docs are at
`/docs` (Swagger) and `/redoc`; the OpenAPI schema at `/openapi.json`.
"""

from __future__ import annotations

import logging

from fastapi import FastAPI

from .. import __version__, service
from ..settings import LOCAL_HOSTS, ServiceSettings, load_service_settings
from .routes import router

log = logging.getLogger("openfi.api")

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
            "OPENFI_API_KEYS is not set — the API is running in OPEN mode with NO "
            "authentication. Set OPENFI_API_KEYS before exposing it beyond localhost."
        )

    app = FastAPI(title="openfi", version=__version__, description=DESCRIPTION)
    app.state.settings = settings

    if settings.cors_origins:
        from fastapi.middleware.cors import CORSMiddleware

        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(settings.cors_origins),
            allow_methods=["GET", "POST"],
            allow_headers=["Authorization", "X-API-Key", "Content-Type"],
        )

    if not settings.auth_enabled:
        from fastapi.middleware.trustedhost import TrustedHostMiddleware

        # A web page can point its own domain at 127.0.0.1 (DNS rebinding) and read
        # the data as same-origin; its Host header gives it away. IPv6 hosts come
        # in brackets.
        app.add_middleware(
            TrustedHostMiddleware,
            allowed_hosts=[f"[{h}]" if ":" in h else h for h in LOCAL_HOSTS],
        )

    app.include_router(router)
    return app
