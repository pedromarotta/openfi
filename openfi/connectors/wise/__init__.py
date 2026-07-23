"""Wise connector — read-only multi-currency balances via the official API.

Registers only when WISE_API_TOKEN is set. Balances land as fiat Accounts, one
per (profile, currency).
"""

from __future__ import annotations

from openfi.core.registry import ConnectorSpec, register
from openfi.core.session import make_session

from .config import WiseSettings, load_settings
from .operations import make_registry


def _build_session(settings: WiseSettings):
    settings.require("api_token")
    return make_session(settings)


def setup() -> None:
    s = load_settings()
    if s.api_token:
        register(ConnectorSpec(
            name="wise",
            load_settings=load_settings,
            build_session=_build_session,
            registry=make_registry(),
            cadence="daily",
        ))


setup()
