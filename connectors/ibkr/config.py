"""Interactive Brokers Flex Web Service settings (env-prefixed IBKR_*).

Auth is a Flex token (generated in Client Portal, ~1-year life) + a Query ID.
No OAuth, no cookies — each call is a stateless GET with the token. The report's
date window is defined in the Client Portal query (IBKR_QUERY_ID), not via API.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv

from core.config import REPO_ROOT, BaseSettings, _bool


@dataclass(frozen=True)
class IBKRSettings(BaseSettings):
    flex_token: str = ""
    query_id: str = ""
    # Rolling incremental window (days) the daily sync requests via fd/td override.
    # 0 = disabled -> use the query's own configured period. A small overlap (e.g.
    # 7) keeps each refresh light while tolerating missed runs / late postings.
    incremental_days: int = 0


def load_settings() -> IBKRSettings:
    load_dotenv(REPO_ROOT / ".env", override=False)
    return IBKRSettings(
        backend=os.getenv("IBKR_BACKEND", "httpx").strip() or "httpx",
        impersonate=os.getenv("IBKR_IMPERSONATE", "chrome").strip() or "chrome",
        base_url=os.getenv("IBKR_BASE_URL",
                           "https://ndcdyn.interactivebrokers.com").rstrip("/"),
        read_only=_bool(os.getenv("IBKR_READ_ONLY"), default=True),
        proxy=(os.getenv("IBKR_PROXY") or "").strip() or None,
        flex_token=os.getenv("IBKR_FLEX_TOKEN", ""),
        query_id=os.getenv("IBKR_QUERY_ID", ""),
        incremental_days=int(os.getenv("IBKR_INCREMENTAL_DAYS", "0") or "0"),
    )
