"""Belo transaction-email parser — reconstruct the ledger from receipt emails.

Belo is app-only and heavily hardened (SSL pinning + PairIP + root detection; see
memory belo-native-app-only), so a live API connector is impractical. But Belo
emails a receipt for EVERY operation from `transaction@belo.app`, carrying amount,
currency, counterparty, a timestamp (in the subject) and a stable operation id
(in the "Ver comprobante" link). This pure parser turns one such email into one
`Transaction`. Fetching the emails (Gmail API / IMAP) is a separate concern kept
out of here, so this unit-tests offline against saved fixtures.

Email shapes handled (es-AR):
    "Compra exitosa  … Hiciste una compra de $104.060 en MERPAGO*…"      debit  ARS
    "… Hiciste una compra de 61,8 USDT en DUFRY"                          debit  USDT
    "Envio exitoso  … Enviaste $88.889 a Tomas Merlo"                     debit  ARS
    "Retiro exitoso … Retiraste 2500 USDC a 0x7453…"                     debit  USDC
    "Depósito exitoso … recibió un depósito de $39.000"                   credit ARS
    "… recibió una transferencia de 7 USDT de Tomas…"                    credit USDT
    "Recibiste una transferencia en dólares … Se acreditó … 7143,37 USDC" credit USDC
    "Recibiste un reembolso de 3,79 USDT por tu compra en UBER…"          credit USDT
"""

from __future__ import annotations

import re
from html import unescape
from typing import Any

from openfi.core.models import Transaction
from openfi.core.operations import _num

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")

# Operation classification, in priority order (first match wins). Sign: +1 credit,
# -1 debit. "reembolso" must precede "compra" (a refund text mentions the purchase);
# "dep[oó]sito"/"reembolso" precede the generic "recib" (received) so the more
# specific credit kind wins — the sign is the same either way.
_KINDS: list[tuple[re.Pattern[str], str, int]] = [
    (re.compile(r"reembolso", re.I), "refund", +1),
    (re.compile(r"dep[oó]sito", re.I), "deposit", +1),
    (re.compile(r"recib|acredit", re.I), "received", +1),
    (re.compile(r"compra", re.I), "purchase", -1),
    (re.compile(r"env[ií]|enviaste", re.I), "send", -1),
    (re.compile(r"retir", re.I), "withdrawal", -1),
]

# Readable fallback when no merchant/counterparty is present in the email
# (e.g. "Se acreditó … en tu cuenta" carries no payer).
_KIND_LABELS = {
    "refund": "Reembolso", "deposit": "Depósito", "received": "Transferencia recibida",
    "purchase": "Compra", "send": "Envío", "withdrawal": "Retiro", "unknown": "Operación",
}
# Description tails that are boilerplate, not a real counterparty/merchant.
_JUNK_DESC = re.compile(r"^(tu cuenta|en tu cuenta|una cuenta propia)\b", re.I)

# First monetary token in the body: optional $/US$/U$D symbol, es-AR number,
# optional crypto/fiat ticker suffix.
_AMOUNT_RE = re.compile(
    r"(?P<sym>US\$|U\$D|\$)?\s*"
    r"(?P<num>\d[\d.]*(?:,\d+)?)\s*"
    r"(?P<cur>USDT|USDC|USDC?|BTC|ETH|DAI|ARS|USD)?\b",
    re.I,
)
_ID_RE = re.compile(r"activity-detail(?:%2F|/)(\d+)")
_SUBJ_DATE_RE = re.compile(r"(\d{1,2})/(\d{1,2})/(\d{4})\s+(\d{1,2}):(\d{2}):(\d{2})")
# Cut the description at the first emoji / trailing boilerplate.
_DESC_CUT_RE = re.compile(r"(?:[\U0001F000-\U0001FAFF←-➿]|Ver comprobante|Si no reconoc)")


def _plain(html_or_text: str) -> str:
    return _WS_RE.sub(" ", unescape(_TAG_RE.sub(" ", html_or_text or ""))).strip()


def _iso_date(subject: str) -> str:
    m = _SUBJ_DATE_RE.search(subject or "")
    if not m:
        return ""
    d, mo, y, h, mi, s = m.groups()
    return f"{y}-{int(mo):02d}-{int(d):02d}T{int(h):02d}:{mi}:{s}"


def _classify(text: str) -> tuple[str, int]:
    for pat, kind, sign in _KINDS:
        if pat.search(text):
            return kind, sign
    return "unknown", -1


def _currency(sym: str | None, cur: str | None) -> str:
    if cur:
        return cur.upper()
    if sym and ("U$D" in sym or "US$" in sym.upper()):
        return "USD"
    if sym == "$":
        return "ARS"          # Belo fiat receipts are ARS
    return ""


def _description(text: str, after: int) -> str:
    tail = text[after:].strip()
    tail = _DESC_CUT_RE.split(tail, maxsplit=1)[0].strip()
    # drop leading connector words: "en …", "a …", "de …"
    tail = re.sub(r"^(en|a|de|por tu compra en)\s+", "", tail, flags=re.I).strip()
    if _JUNK_DESC.match(tail):          # boilerplate, not a real merchant/counterparty
        return ""
    return tail[:120]


def parse_operation_email(msg: dict[str, Any]) -> Transaction | None:
    """Map one Belo receipt email (a Gmail-style dict) to a Transaction, or None
    if it isn't a parseable operation email.

    `msg` needs: subject, and one of htmlBody / plaintextBody / snippet.
    """
    subject = msg.get("subject", "") or ""
    body_html = msg.get("htmlBody") or msg.get("plaintextBody") or ""
    text = _plain(body_html) or (msg.get("snippet", "") or "")
    if not text:
        return None

    kind, sign = _classify(text)
    m = _AMOUNT_RE.search(text)
    if not m:
        return None
    amount = _num(m.group("num"))
    if amount is None:
        return None
    currency = _currency(m.group("sym"), m.group("cur"))
    if not currency:
        return None

    op_id = None
    mid = _ID_RE.search(body_html)
    if mid:
        op_id = mid.group(1)

    # Some subjects omit the timestamp ("Recibiste un depósito en dólares 💵");
    # fall back to the email's own RFC date, which the Gmail dict carries.
    date = _iso_date(subject) or (msg.get("date", "") or "")
    return Transaction(
        date=date,
        description=_description(text, m.end()) or _KIND_LABELS.get(kind, kind),
        amount=round(sign * amount, 8),
        currency=currency,
        voucher=op_id,
        source="belo",
        external_id=f"belo:{op_id}" if op_id else None,
        raw={"kind": kind, "subject": subject, "gmail_id": msg.get("id")},
    )
