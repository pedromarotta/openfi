"""Wise settings (env-prefixed WISE_*). Read-only multi-currency balances.

Personal API token from wise.com > Settings > API tokens. A read token is enough;
balances are fetched over the documented public API (api.wise.com). Registers only
when WISE_API_TOKEN is set.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv

from openfi.core.config import BaseSettings, _bool


@dataclass(frozen=True)
class WiseSettings(BaseSettings):
    api_token: str = ""


def load_settings() -> WiseSettings:
    load_dotenv(override=False)
    return WiseSettings(
        backend=os.getenv("WISE_BACKEND", "httpx").strip() or "httpx",
        base_url=os.getenv("WISE_BASE_URL", "https://api.wise.com").rstrip("/"),
        read_only=_bool(os.getenv("WISE_READ_ONLY"), default=True),
        proxy=(os.getenv("WISE_PROXY") or "").strip() or None,
        api_token=os.getenv("WISE_API_TOKEN", ""),
    )
