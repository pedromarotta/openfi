"""Binance connector — read-only Spot balances via the official REST API.

Uses a Binance API key with ONLY "Enable Reading" turned on (API Management on
binance.com). Requests are HMAC-SHA256 signed; the write-guard plus the
read-only key mean nothing here can move funds. Registers only when
BINANCE_API_KEY + BINANCE_API_SECRET are set.
"""

from __future__ import annotations

from openfi.core.registry import ConnectorSpec, register
from openfi.core.session import make_session

from .config import BinanceSettings, load_settings
from .operations import make_registry


def _build_session(settings: BinanceSettings):
    settings.require("api_key", "api_secret")
    return make_session(settings)


def setup() -> None:
    s = load_settings()
    if s.api_key and s.api_secret:
        register(ConnectorSpec(
            name="binance",
            load_settings=load_settings,
            build_session=_build_session,
            registry=make_registry(),
            cadence="hourly",
        ))


setup()
