"""FastAPI dependencies: service settings, per-request DB, and API-key auth.

Auth model (single-tenant, self-hosted): the operator sets `OPENFI_API_KEYS` and
hands one key to each app that should read the data. A request authenticates with
either header::

    Authorization: Bearer <key>
    X-API-Key: <key>

If no keys are configured the service runs in OPEN mode (no auth) — convenient for
local use, and logged loudly at startup so it's never a silent surprise. In open
mode only this machine is answered (see app.py) and other sites can't trigger a sync.
Keys are compared in constant time.
"""

from __future__ import annotations

import hmac

from fastapi import Depends, Header, HTTPException, Request, status

from openfi.storage import db

from ..settings import ServiceSettings


def get_settings(request: Request) -> ServiceSettings:
    return request.app.state.settings


def get_conn(settings: ServiceSettings = Depends(get_settings)):
    """A migrated SQLite connection scoped to this request. check_same_thread is
    off so the connection is usable across the ASGI threadpool; each request gets
    its own, so no two threads ever touch the same connection concurrently."""
    conn = db.connect(settings.db_path, check_same_thread=False)
    try:
        yield conn
    finally:
        conn.close()


def _key_matches(candidate: str, allowed: tuple[str, ...]) -> bool:
    return any(hmac.compare_digest(candidate, k) for k in allowed)


def require_key(
    settings: ServiceSettings = Depends(get_settings),
    authorization: str | None = Header(default=None),
    x_api_key: str | None = Header(default=None),
) -> None:
    """Gate an endpoint behind the API key(s). No-op when auth is disabled."""
    if not settings.auth_enabled:
        return
    presented = x_api_key
    if not presented and authorization and authorization.lower().startswith("bearer "):
        presented = authorization[7:].strip()
    if not presented or not _key_matches(presented, settings.api_keys):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid API key (send 'Authorization: Bearer <key>' "
                   "or 'X-API-Key: <key>').",
            headers={"WWW-Authenticate": "Bearer"},
        )


def require_own_origin(
    request: Request,
    settings: ServiceSettings = Depends(get_settings),
    origin: str | None = Header(default=None),
) -> None:
    """In open mode, refuse a POST sent by another website's page. Browsers always
    send Origin on those; curl and the Python client don't."""
    if settings.auth_enabled or origin is None:
        return
    if origin != str(request.base_url).rstrip("/") and origin not in settings.cors_origins:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Cross-origin request refused (see OPENFI_CORS_ORIGINS).")
