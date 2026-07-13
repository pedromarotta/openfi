"""Galicia connector — read-only replay + browser-driven movements.

Balances (get_seccion_mis_cuentas) replay over a cookie-seeded curl Session;
movements (get_movimientos_cuenta) are browser-driven (stateful SSO), so they go
through the Playwright movimientos driver. Both reuse the galicia parsers.
Importing this package registers the Galicia ConnectorSpec.
"""

from __future__ import annotations

from typing import Any

from open_finance_arg.core.registry import ConnectorSpec, register

from . import operations as gops
from .config import Settings, load_settings


def _build_session(settings: Settings):
    """Reuse the cookies the Playwright login saved; None if not logged in yet
    (sync_one then records an error for galicia rather than crashing)."""
    from .fallback.playwright_login import session_from_saved_cookies
    return session_from_saved_cookies(settings)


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

register(SPEC)
