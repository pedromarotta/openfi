"""Belo settings (env-prefixed BELO_*).

Belo has no documented public API, so this connector is browser-driven (scrape):
log into the web app, intercept the holdings response. Auth is user/pass (+ a
likely OTP cleared by hand on first login), exactly like the Galicia browser
flow. Confirm BELO_BASE_URL against the real web app during the capture step.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv

from core.config import REPO_ROOT, BaseSettings, _bool


@dataclass(frozen=True)
class BeloSettings(BaseSettings):
    user: str = ""
    password: str = ""


def load_settings() -> BeloSettings:
    load_dotenv(REPO_ROOT / ".env", override=False)
    return BeloSettings(
        backend=os.getenv("BELO_BACKEND", "curl_cffi").strip() or "curl_cffi",
        impersonate=os.getenv("BELO_IMPERSONATE", "chrome").strip() or "chrome",
        # TODO(confirm): the real Belo web-app origin (verified during capture).
        base_url=os.getenv("BELO_BASE_URL", "https://app.belo.app").rstrip("/"),
        read_only=_bool(os.getenv("BELO_READ_ONLY"), default=True),
        proxy=(os.getenv("BELO_PROXY") or "").strip() or None,
        user=os.getenv("BELO_USER", ""),
        password=os.getenv("BELO_PASS", ""),
    )
