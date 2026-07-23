"""ARQ Finance (formerly DolarApp) settings — EMAIL channel.

ARQ is an app-only USD wallet + US-stocks/ETF broker; it emails a receipt for
every transfer/payment (no public API). Transactions are reconstructed from those
emails over IMAP, sharing the same mailbox as other email connectors (a Gmail App
Password). Registers when IMAP creds are set (ARQ_IMAP_* or shared GMAIL_*).

Investment HOLDINGS arrive only as a monthly PDF statement (Alpaca Securities) —
not parsed yet (needs PDF extraction); this connector covers transactions.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv

from openfi.core.config import BaseSettings


@dataclass(frozen=True)
class ArqSettings(BaseSettings):
    imap_host: str = "imap.gmail.com"
    imap_user: str = ""
    imap_password: str = ""
    sender: str = "arqfinance.com"
    since_days: int = 45


def load_settings() -> ArqSettings:
    load_dotenv(override=False)
    return ArqSettings(
        backend="httpx",
        read_only=True,
        imap_host=os.getenv("ARQ_IMAP_HOST", "imap.gmail.com").strip() or "imap.gmail.com",
        imap_user=(os.getenv("ARQ_IMAP_USER") or os.getenv("GMAIL_USER") or "").strip(),
        imap_password=(os.getenv("ARQ_IMAP_PASSWORD") or os.getenv("GMAIL_APP_PASSWORD") or ""),
        sender=os.getenv("ARQ_EMAIL_SENDER", "arqfinance.com").strip() or "arqfinance.com",
        since_days=int(os.getenv("ARQ_EMAIL_SINCE_DAYS", "45") or "45"),
    )
