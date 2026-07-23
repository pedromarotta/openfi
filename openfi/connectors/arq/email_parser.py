"""ARQ Finance transaction-email parser (pure).

Reconstructs transfers/payments from ARQ receipt emails. Amounts are en-US
(comma thousands, dot decimal) and USD — NOT es-AR — so this uses its own number
parser, unlike the Belo parser. Marketing/statement emails yield None.

Templates (subject-driven, confirmed from real mail):
    "You sent 2,497 USD to Pedro Marotta"        -> debit  2497 USD, cp "Pedro Marotta"
    "You sent 8 USD to Pedro Marotta"            -> debit  8 USD
    "You received 100 USD from ACME"             -> credit 100 USD, cp "ACME"
Marketing ("Invite friends…", "Move your investments", statements) -> None.
"""

from __future__ import annotations

import re
from html import unescape
from typing import Any

from openfi.core.models import Transaction

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
# "sent 2,497 USD" / "received 100 USD"
_AMOUNT_RE = re.compile(
    r"\b(?P<dir>sent|received)\s+(?P<num>\d[\d,]*(?:\.\d+)?)\s+(?P<cur>[A-Z]{3})\b", re.I)
_CP_RE = re.compile(r"\b(?:to|from)\s+(.+?)\s*$")


def _plain(html_or_text: str) -> str:
    return _WS_RE.sub(" ", unescape(_TAG_RE.sub(" ", html_or_text or ""))).strip()


def _us_num(s: str) -> float | None:
    try:
        return float(s.replace(",", ""))
    except ValueError:
        return None


def parse_operation_email(msg: dict[str, Any]) -> Transaction | None:
    subject = (msg.get("subject") or "").strip()
    text = _plain(msg.get("htmlBody") or msg.get("plaintextBody") or "") \
        or (msg.get("snippet") or "")
    # Subject carries the clean "You sent/received X CUR to/from Y" line.
    hay = f"{subject} — {text}"
    m = _AMOUNT_RE.search(subject) or _AMOUNT_RE.search(hay)
    if not m:
        return None                      # marketing / statement / non-transaction
    amount = _us_num(m.group("num"))
    if amount is None:
        return None
    sign = -1 if m.group("dir").lower() == "sent" else 1

    cp = ""
    cpm = _CP_RE.search(subject)
    if cpm:
        cp = cpm.group(1).strip()

    mid = (msg.get("id") or "").strip()
    return Transaction(
        date=msg.get("date", "") or "",
        description=cp or ("sent" if sign < 0 else "received"),
        amount=round(sign * amount, 2),
        currency=m.group("cur").upper(),
        source="arq",
        external_id=f"arq:{mid}" if mid else None,
        raw={"subject": subject, "gmail_id": msg.get("id")},
    )
