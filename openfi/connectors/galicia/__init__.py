"""Galicia connector — read-only replay + browser-driven movements.

Balances (get_seccion_mis_cuentas) replay over a cookie-seeded curl Session;
movements (get_movimientos_cuenta) are browser-driven (stateful SSO), so they go
through the Playwright movimientos driver. Both reuse the galicia parsers.
Registered only when GALICIA_DNI, GALICIA_USUARIO and GALICIA_CLAVE are all set.
"""

from __future__ import annotations

from typing import Any

from openfi.core.registry import ConnectorSpec, register

from . import operations as gops
from .config import Settings, load_settings


def _build_session(settings: Settings):
    """Reuse the cookies the Playwright login saved; on the first run, when there
    are none, open a browser to log in (and save them for next time)."""
    from .fallback.playwright_login import (
        session_from_browser_login,
        session_from_saved_cookies,
    )
    session = session_from_saved_cookies(settings)
    return session if session is not None else session_from_browser_login(settings)


def _browser_runner(settings: Settings, op: Any, params: dict | None) -> str:
    """Drive the SSO + account selection in a browser and return the raw
    GetMovimientosCuenta body for op.parse()."""
    from .fallback.playwright_movimientos import fetch_movimientos_raw
    return fetch_movimientos_raw(settings, **(params or {}))


SPEC = ConnectorSpec(
    name="galicia",
    load_settings=load_settings,
    build_session=_build_session,
    registry=gops.REGISTRY,
    cadence="daily",
    browser_runner=_browser_runner,
)

_s = load_settings()
if _s.dni and _s.usuario and _s.clave:
    register(SPEC)
