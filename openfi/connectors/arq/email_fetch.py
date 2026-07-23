"""ARQ email fetch — thin wrapper over the shared IMAP helper."""

from __future__ import annotations

import imaplib

from .._email import fetch_sender, imap_connect
from .config import ArqSettings


def connect(settings: ArqSettings) -> imaplib.IMAP4_SSL:
    settings.require("imap_host", "imap_user", "imap_password")
    return imap_connect(settings.imap_host, settings.imap_user, settings.imap_password)


def fetch_raw(conn: imaplib.IMAP4_SSL, settings: ArqSettings, params: dict | None) -> str:
    params = params or {}
    since_days = int(params.get("since_days", settings.since_days))
    return fetch_sender(conn, settings.sender, since_days)
