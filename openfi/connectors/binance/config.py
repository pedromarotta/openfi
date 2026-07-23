"""Binance settings (env-prefixed BINANCE_*). Read-only Spot connector.

Create the key at binance.com > Account > API Management with ONLY "Enable
Reading" enabled (no trading, no withdrawals). base_url is the global endpoint;
override for a regional/testnet host if needed.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv

from openfi.core.config import BaseSettings, _bool


@dataclass(frozen=True)
class BinanceSettings(BaseSettings):
    api_key: str = ""
    api_secret: str = ""
    recv_window: int = 5000


def load_settings() -> BinanceSettings:
    load_dotenv(override=False)
    return BinanceSettings(
        backend=os.getenv("BINANCE_BACKEND", "httpx").strip() or "httpx",
        base_url=os.getenv("BINANCE_BASE_URL", "https://api.binance.com").rstrip("/"),
        read_only=_bool(os.getenv("BINANCE_READ_ONLY"), default=True),
        proxy=(os.getenv("BINANCE_PROXY") or "").strip() or None,
        api_key=os.getenv("BINANCE_API_KEY", ""),
        api_secret=os.getenv("BINANCE_API_SECRET", ""),
        recv_window=int(os.getenv("BINANCE_RECV_WINDOW", "5000") or "5000"),
    )
