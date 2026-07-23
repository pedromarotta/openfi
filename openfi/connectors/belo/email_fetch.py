"""Belo email fetch (the impure I/O half; pairs with pure email_parser).

Thin wrapper over the shared `connectors._email` IMAP helper — connects to the
mailbox and pulls `transaction@belo.app` receipts as JSON for parse_transactions().
"""

from __future__ import annotations

import imaplib

from .._email import fetch_sender, imap_connect
from .config import BeloSettings


def connect(settings: BeloSettings) -> imaplib.IMAP4_SSL:
    settings.require("imap_host", "imap_user", "imap_password")
    return imap_connect(settings.imap_host, settings.imap_user, settings.imap_password)


def fetch_raw(conn: imaplib.IMAP4_SSL, settings: BeloSettings, params: dict | None) -> str:
    params = params or {}
    since_days = int(params.get("since_days", settings.since_days))
    return fetch_sender(conn, settings.sender, since_days)
