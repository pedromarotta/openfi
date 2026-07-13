"""Belo connector — browser-scraped crypto holdings (no public API).

Registered only when BELO_USER is set, so it stays hidden until configured.
Verifying the scrape requires a one-time headed capture (login + OTP).
"""

from __future__ import annotations

from typing import Any

from open_finance_arg.core.registry import ConnectorSpec, register

from .config import BeloSettings, load_settings
from .operations import make_registry


def _browser_runner(settings: BeloSettings, op: Any, params: dict | None) -> str:
    from .fallback.playwright_belo import fetch_holdings_raw
    return fetch_holdings_raw(settings, **(params or {}))


def _no_session(settings: BeloSettings):
    return None  # browser-only connector


if load_settings().user:
    register(ConnectorSpec(
        name="belo",
        load_settings=load_settings,
        build_session=_no_session,
        registry=make_registry(),
        cadence="daily",            # browser-driven; run headed when at the machine
        browser_runner=_browser_runner,
    ))
