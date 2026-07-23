"""Belo settings (env-prefixed BELO_*).

Belo is native-app-only but its API (api.belo.app) is a plain REST service with a
Bearer-JWT auth and no request signing/attestation — only SSL pinning, which is
irrelevant to a direct client. So this is a direct API connector (recovered by
static analysis of the app; see memory belo-native-app-only): POST /auth/login
{email,password} -> (possible email OTP) -> {accessToken, refreshToken}; reads use
Authorization: Bearer <accessToken>; refresh via POST /refresh-token.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv

from openfi.core.config import BaseSettings, _bool


@dataclass(frozen=True)
class BeloSettings(BaseSettings):
    user: str = ""
    password: str = ""
    # Email channel (the shipped Belo path): pull transaction@belo.app receipts
    # over IMAP. imap_user/imap_password gate registration.
    imap_host: str = "imap.gmail.com"
    imap_user: str = ""
    imap_password: str = ""          # a Gmail *app password*, not the login pass
    sender: str = "transaction@belo.app"
    since_days: int = 45             # IMAP SINCE window; raise for a one-off backfill


def load_settings() -> BeloSettings:
    load_dotenv(override=False)
    return BeloSettings(
        backend=os.getenv("BELO_BACKEND", "curl_cffi").strip() or "curl_cffi",
        impersonate=os.getenv("BELO_IMPERSONATE", "chrome").strip() or "chrome",
        base_url=os.getenv("BELO_BASE_URL", "https://api.belo.app").rstrip("/"),
        read_only=_bool(os.getenv("BELO_READ_ONLY"), default=True),
        proxy=(os.getenv("BELO_PROXY") or "").strip() or None,
        user=os.getenv("BELO_USER", ""),
        password=os.getenv("BELO_PASS", ""),
        imap_host=os.getenv("BELO_IMAP_HOST", "imap.gmail.com").strip() or "imap.gmail.com",
        imap_user=(os.getenv("BELO_IMAP_USER") or os.getenv("GMAIL_USER") or "").strip(),
        imap_password=(os.getenv("BELO_IMAP_PASSWORD") or os.getenv("GMAIL_APP_PASSWORD") or ""),
        sender=os.getenv("BELO_EMAIL_SENDER", "transaction@belo.app").strip() or "transaction@belo.app",
        since_days=int(os.getenv("BELO_EMAIL_SINCE_DAYS", "45") or "45"),
    )
