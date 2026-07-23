"""Shared IMAP fetch for email-channel connectors (Belo, ARQ, …).

One mailbox (a Gmail App Password), many sender-filtered connectors: each provider
connector supplies a `sender` + a pure `parse_operation_email`, and reuses this to
pull matching receipts. Stdlib only (imaplib/email). For the multi-user hosted
service, swap this for a Gmail-API OAuth driver returning the same dict shape.
"""

from __future__ import annotations

import email
import imaplib
import json
from datetime import datetime, timedelta, timezone
from email.header import decode_header, make_header
from email.utils import parsedate_to_datetime
from typing import Any


def imap_connect(host: str, user: str, password: str) -> imaplib.IMAP4_SSL:
    conn = imaplib.IMAP4_SSL(host)
    conn.login(user, password)
    conn.select("INBOX", readonly=True)
    return conn


def _decode(value: str | None) -> str:
    try:
        return str(make_header(decode_header(value or "")))
    except Exception:
        return value or ""


def html_body(msg: email.message.Message) -> str:
    """Prefer text/html (parsers strip tags); fall back to text/plain."""
    html = text = ""
    parts = msg.walk() if msg.is_multipart() else [msg]
    for part in parts:
        ctype = part.get_content_type()
        if ctype not in ("text/html", "text/plain"):
            continue
        try:
            body = (part.get_payload(decode=True) or b"").decode(
                part.get_content_charset() or "utf-8", "replace")
        except Exception:
            continue
        if ctype == "text/html":
            html = html or body
        else:
            text = text or body
    return html or text


def fetch_sender(conn: imaplib.IMAP4_SSL, sender: str, since_days: int) -> str:
    """IMAP-search `FROM sender SINCE <window>` and return messages as JSON.

    Each item: {id, subject, date (ISO), htmlBody}. Idempotent downstream: a wide
    (backfill) or narrow (daily) window both stay correct after dedupe.
    """
    since = (datetime.now(timezone.utc) - timedelta(days=since_days)).strftime("%d-%b-%Y")
    typ, data = conn.search(None, f'(FROM "{sender}" SINCE {since})')
    ids = data[0].split() if data and data and data[0] else []

    out: list[dict[str, Any]] = []
    for mid in ids:
        typ, msg_data = conn.fetch(mid, "(RFC822)")
        if not msg_data or not msg_data[0]:
            continue
        m = email.message_from_bytes(msg_data[0][1])
        iso = ""
        try:
            iso = parsedate_to_datetime(m.get("Date")).astimezone(timezone.utc).isoformat()
        except Exception:
            pass
        out.append({
            "id": _decode(m.get("Message-ID", "")),
            "subject": _decode(m.get("Subject", "")),
            "date": iso,
            "htmlBody": html_body(m),
        })
    return json.dumps(out)
