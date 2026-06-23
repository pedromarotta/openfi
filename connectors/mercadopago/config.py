"""Mercado Pago settings (env-prefixed MP_A_* / MP_B_*)."""

from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv

from core.config import REPO_ROOT, BaseSettings, _bool


@dataclass(frozen=True)
class MPSettings(BaseSettings):
    account_key: str = ""        # "a" | "b"
    access_token: str = ""       # long-lived MP access token (~180d)
    user_id: str = ""            # MP user id (collector/payer id) for direction signing


def load_settings(account_key: str = "a") -> MPSettings:
    load_dotenv(REPO_ROOT / ".env", override=False)
    p = f"MP_{account_key.upper()}_"
    return MPSettings(
        backend=os.getenv("MP_BACKEND", "httpx").strip() or "httpx",
        impersonate=os.getenv("MP_IMPERSONATE", "chrome").strip() or "chrome",
        base_url=os.getenv("MP_BASE_URL", "https://api.mercadopago.com").rstrip("/"),
        read_only=_bool(os.getenv("MP_READ_ONLY"), default=True),
        proxy=(os.getenv("MP_PROXY") or "").strip() or None,
        account_key=account_key,
        access_token=os.getenv(p + "ACCESS_TOKEN", ""),
        user_id=os.getenv(p + "USER_ID", ""),
    )
