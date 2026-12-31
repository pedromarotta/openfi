"""IBKR Flex Web Service: two-step read-only flow + XML parsing.

    GET /AccountManagement/FlexWebService/SendRequest?t=&q=&v=3
        -> <FlexStatementResponse><Status>Success</Status>
              <ReferenceCode>..</ReferenceCode><Url>..</Url></FlexStatementResponse>
    GET {Url}?t=&q={ReferenceCode}&v=3
        -> the FlexQueryResponse statement XML, OR a not-ready response
           (<FlexStatementResponse> with <ErrorCode>1019</ErrorCode> = generation
           in progress -> retry). Codes outside _TRY_AGAIN are hard errors.

IBKR rejects requests without a User-Agent, so we set one. Flex is inherently
read-only (it only generates statements); both calls are GET. Parsing is via
xml.etree, namespace-tolerant (match local tag names), and defensive about
elements being nested under wrappers (OpenPositions/Trades/...) or flat.
"""

from __future__ import annotations

import time
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterator

from openfi.core.errors import AuthError, ConnectorError
from openfi.core.models import Account, Holding, HoldingsSnapshot, Transaction
from openfi.core.operations import Operation, RequestSpec
from openfi.core.session import Response, Session

from .config import IBKRSettings

_UA = {"User-Agent": "openfi-ibkr/1.0"}
_POLL_INTERVAL_S = 7            # SendRequest + polls must stay within 10 req/min
_MAX_POLLS = 12
_RATE_LIMIT_BACKOFF_S = 15      # Flex pacing: 1 req/s, 10 req/min
# The codes IBKR documents as "Please try again shortly":
# https://www.ibkrguides.com/clientportal/performanceandstatements/flex3error.htm
_TRY_AGAIN = {"1001", "1004", "1005", "1006", "1007", "1008", "1009", "1018", "1019", "1021"}

_ASSET_CLASS = {
    "STK": "equity", "BOND": "bond", "CASH": "cash", "OPT": "option",
    "FUND": "fund", "FUT": "future", "CFD": "cfd",
}


def _local(tag: str) -> str:
    return tag.split("}")[-1]


def _iter(root: ET.Element, name: str) -> Iterator[ET.Element]:
    for el in root.iter():
        if _local(el.tag) == name:
            yield el


def _text(root: ET.Element, name: str) -> str | None:
    for el in root.iter():
        if _local(el.tag) == name and el.text:
            return el.text.strip()
    return None


def _f(v: Any) -> float | None:
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _flex_date(v: str | None) -> str:
    """Flex date -> ISO yyyy-mm-dd. The exact shape depends on the query's Date
    Format setting; we handle the two IBKR emits, each optionally carrying a time
    component after ';' or ' ':
      - 'yyyymmdd' (default) / 'yyyy-mm-dd'   e.g. 20260401 / 2026-04-01
      - 'dd/MM/yy' / 'dd/MM/yyyy' (European)  e.g. 01/04/26  (= 1 Apr 2026)
    Set the query's Date Format to yyyyMMdd to keep this unambiguous.
    """
    if not v:
        return ""
    head = v.split(";")[0].split(" ")[0]          # drop any ;hhmmss / hhmmss time
    digits = head.replace("-", "")
    if len(digits) >= 8 and digits[:8].isdigit():
        return f"{digits[:4]}-{digits[4:6]}-{digits[6:8]}"
    parts = head.split("/")                        # dd/MM/yy or dd/MM/yyyy
    if len(parts) == 3 and all(p.isdigit() for p in parts):
        d, m, y = parts
        y = ("20" + y) if len(y) == 2 else y
        return f"{y}-{m.zfill(2)}-{d.zfill(2)}"
    return head[:10]


# --- step 1: SendRequest ---------------------------------------------------
def _parse_send_request(text: str) -> tuple[str, str]:
    root = ET.fromstring(text)
    status = _text(root, "Status")
    if status != "Success":
        code = _text(root, "ErrorCode")
        msg = _text(root, "ErrorMessage")
        raise AuthError(f"Flex SendRequest failed: status={status} code={code} ({msg})")
    ref = _text(root, "ReferenceCode")
    url = _text(root, "Url")
    if not ref or not url:
        raise ConnectorError(f"Flex SendRequest missing ReferenceCode/Url: {text[:200]}")
    return ref, url


# --- step 2: GetStatement readiness ---------------------------------------
def _statement_state(text: str) -> str:
    """'ready' | 'in_progress' | raises on hard error.

    A ready statement is <FlexQueryResponse>. Not-ready is <FlexStatementResponse>
    with a "try again" code. Any other FlexStatementResponse error is hard.
    """
    root = ET.fromstring(text)
    if _local(root.tag) == "FlexQueryResponse":
        return "ready"
    # FlexStatementResponse (error/in-progress envelope)
    code = _text(root, "ErrorCode")
    if code in _TRY_AGAIN:
        return "in_progress"
    msg = _text(root, "ErrorMessage")
    raise AuthError(f"Flex GetStatement error: code={code} ({msg})")


# --- date-window helpers ---------------------------------------------------
# The Flex Web Service SendRequest accepts optional From/To Date overrides
# (fd/td, yyyymmdd) that replace the query's configured period. Each request is
# still capped at 365 days, so longer history is fetched as a sequence of windows.
_MAX_WINDOW_DAYS = 365


def _yyyymmdd(d: date) -> str:
    return d.strftime("%Y%m%d")


def backfill_windows(since: date, until: date, window_days: int = _MAX_WINDOW_DAYS,
                     overlap_days: int = 5) -> list[tuple[str, str]]:
    """Split [since, until] into (fd, td) windows of <= window_days, oldest first,
    each overlapping the previous by overlap_days so late-posting/edge rows are
    never dropped (dedupe makes the overlap free). Pure — unit-tested."""
    window_days = min(window_days, _MAX_WINDOW_DAYS)
    out: list[tuple[str, str]] = []
    start = since
    while start <= until:
        end = min(start + timedelta(days=window_days - 1), until)
        out.append((_yyyymmdd(start), _yyyymmdd(end)))
        if end >= until:
            break
        start = end - timedelta(days=overlap_days) + timedelta(days=1)
    return out


# --- driver ----------------------------------------------------------------
def flex_statement_driver(session: Session, settings: IBKRSettings, params: dict | None) -> str:
    settings.require("flex_token", "query_id")
    params = params or {}
    q: dict[str, Any] = {"t": settings.flex_token, "q": settings.query_id, "v": 3}
    # Explicit window (backfill) wins; otherwise fall back to a rolling incremental
    # window if IBKR_INCREMENTAL_DAYS is set; otherwise use the query's own period.
    fd = params.get("fd")
    td = params.get("td")
    if not fd and not td and settings.incremental_days:
        end = datetime.now(timezone.utc).date()
        fd = _yyyymmdd(end - timedelta(days=settings.incremental_days))
        td = _yyyymmdd(end)
    if fd:
        q["fd"] = fd
    # Request SendRequest, handling the transient cases (Flex pacing is 1 req/s,
    # 10 req/min — so we sleep before each call):
    #   1003 "not available" / 1004 "incomplete" — the To Date isn't a finalized
    #        statement yet (today/future, weekend, mid-generation): step td back a
    #        day to the last finalized statement (the daily sync covers the gap).
    #   1018 "Too many requests" and the other "try again" codes: back off and
    #        retry the same td.
    ref = url = None
    td_steps, retries = 6, 4
    while ref is None:
        if td:
            q["td"] = td
        time.sleep(1)                       # respect the 1 req/s pacing
        sr = session.request("GET", "/AccountManagement/FlexWebService/SendRequest",
                             params=q, headers=_UA)
        try:
            ref, url = _parse_send_request(sr.text)
        except AuthError as e:
            msg = str(e).lower()
            if ("not available" in msg or "incomplete" in msg) and td and td_steps > 0:
                td = _yyyymmdd(datetime.strptime(td, "%Y%m%d").date() - timedelta(days=1))
                td_steps -= 1
                continue
            if _text(ET.fromstring(sr.text), "ErrorCode") in _TRY_AGAIN and retries > 0:
                time.sleep(_RATE_LIMIT_BACKOFF_S)
                retries -= 1
                continue
            raise
    for _ in range(_MAX_POLLS):
        st = session.request("GET", url,
                             params={"t": settings.flex_token, "q": ref, "v": 3}, headers=_UA)
        state = _statement_state(st.text)
        if state == "ready":
            return st.text
        time.sleep(_POLL_INTERVAL_S)
    code = _text(ET.fromstring(st.text), "ErrorCode")
    raise AuthError(f"Flex statement not ready after polling (ErrorCode {code} persisted)")


# --- parse statement -------------------------------------------------------
def parse_flex(resp: Response) -> list:
    root = ET.fromstring(resp.text)
    out: list = []

    for p in _iter(root, "OpenPosition"):
        a = p.attrib
        cat = (a.get("assetCategory") or "").upper()
        out.append(Holding(
            source="ibkr",
            account_id=a.get("accountId", ""),
            symbol=a.get("symbol", ""),
            quantity=_f(a.get("position")) or 0.0,
            asset_class=_ASSET_CLASS.get(cat, cat.lower() or "equity"),
            currency=a.get("currency", ""),
            avg_cost=_f(a.get("costBasisPrice")),
            market_price=_f(a.get("markPrice")),
            market_value=_f(a.get("positionValue")),
            unrealized_pl=_f(a.get("fifoPnlUnrealized")),
            as_of=_flex_date(a.get("reportDate")),
            raw=dict(a),
        ))
    # The section is there but empty: nothing is held any more. Without the section
    # the query just didn't ask, so stored holdings stay. Real IBKR output for an
    # account with no positions has not been seen; this shape is assumed.
    if not out and next(_iter(root, "OpenPositions"), None) is not None:
        out.append(HoldingsSnapshot([]))

    for t in _iter(root, "Trade"):
        a = t.attrib
        out.append(Transaction(
            date=_flex_date(a.get("tradeDate") or a.get("dateTime")),
            description=f"{a.get('buySell', '')} {a.get('symbol', '')}".strip(),
            amount=_f(a.get("netCash")) or 0.0,
            currency=a.get("currency", ""),
            voucher=a.get("orderID") or None,
            source="ibkr",
            external_id=a.get("tradeID") or None,
            account_id=a.get("accountId"),
            raw=dict(a),
        ))

    for ct in _iter(root, "CashTransaction"):
        a = ct.attrib
        out.append(Transaction(
            date=_flex_date(a.get("dateTime") or a.get("reportDate")),
            description=f"{a.get('type', '')} {a.get('description', '')}".strip(),
            amount=_f(a.get("amount")) or 0.0,
            currency=a.get("currency", ""),
            source="ibkr",
            external_id=a.get("transactionID") or None,
            account_id=a.get("accountId"),
            raw=dict(a),
        ))

    for c in _iter(root, "CashReportCurrency"):
        a = c.attrib
        ccy = a.get("currency", "")
        if ccy in ("", "BASE_SUMMARY"):   # skip the aggregated pseudo-currency row
            continue
        out.append(Account(
            id=f"{a.get('accountId', '')}_{ccy}",
            kind="brokerage",
            currency=ccy,
            number=a.get("accountId", ""),
            balance=_f(a.get("endingCash")),
            account_type="investment",
            source="ibkr",
            raw=dict(a),
        ))
    return out


def _no_build(params: dict[str, Any], s: IBKRSettings) -> RequestSpec:  # pragma: no cover
    raise NotImplementedError("get_flex_statement is a driver op; build() is not used")


def flex_op() -> Operation:
    return Operation(
        name="get_flex_statement",
        description="IBKR Flex statement: positions + trades + cash (two-step read-only).",
        build=_no_build,
        parse=parse_flex,
        transport="api",
        driver=flex_statement_driver,
    )


def make_registry() -> dict[str, Operation]:
    op = flex_op()
    return {op.name: op}
