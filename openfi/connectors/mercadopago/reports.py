"""Mercado Pago Account-Money via the Reports API (release_report).

This is the authoritative MP source: a CSV statement with a running balance and
both credit (inbound) and debit (outbound) movements — verified live. It's a
multi-step read-POST flow (POST generates a read-only document; no money moves),
whitelisted in core.guard.READ_POST_ALLOWLIST:

    POST /v1/account/release_report {begin_date,end_date}  -> 202 (generate)
    poll GET /v1/account/release_report/list               -> wait for file_name
    GET  /v1/account/release_report/{file_name}            -> CSV

CSV amounts are dot-decimal (e.g. 1577168.33), so parse with float, NOT the
es-AR _num helper. We use release_report as the single MP movements+balance
source (payments/search is left out of the live registry to avoid double counts).

ARS ONLY: this report is hard-bound to the account's ARS account (account_id /
currency_id params are ignored). MP USD (cuenta remunerada en dólares / MEP) has
no read API and the per-currency balance endpoints are 403 — USD is a known gap,
to be covered by a future MP portal-scrape connector. See memory mp-api-ars-only.
"""

from __future__ import annotations

import csv
import hashlib
import io
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from openfi.core.errors import AuthError, ConnectorError
from openfi.core.models import Account, MovementsPage, Transaction
from openfi.core.operations import Operation, RequestSpec
from openfi.core.session import Response

from .config import MPSettings

_FAMILY = "release_report"
_POLL_INTERVAL_S = 5
_MAX_POLLS = 24            # ~120s


def _f(v: Any) -> float | None:
    """Parse a dot-decimal report amount; '' / None -> None."""
    s = (str(v) if v is not None else "").strip()
    if s in ("", "-"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _auth(s: MPSettings) -> dict[str, str]:
    return {"Authorization": f"Bearer {s.access_token}", "Accept": "application/json"}


def _iso(d: datetime) -> str:
    return d.strftime("%Y-%m-%dT%H:%M:%SZ")


def _list_files(session, s: MPSettings, *, required: bool = False) -> list[dict]:
    r = session.request("GET", f"/v1/account/{_FAMILY}/list", headers=_auth(s))
    if not r.ok:
        if required:
            raise ConnectorError(f"release_report list -> {r.status_code}")
        return []
    data = r.json()
    return data if isinstance(data, list) else (data.get("results") or [])


def release_report_driver(session, settings: MPSettings, params: dict | None) -> str:
    """Generate, poll, and download the account-money CSV. Returns raw CSV text."""
    settings.require("access_token")
    params = params or {}
    end = datetime.now(timezone.utc).replace(microsecond=0)
    days = int(params.get("days", 32))
    begin = params.get("begin_date") or _iso(end - timedelta(days=days))
    fin = params.get("end_date") or _iso(end)

    # Without this list, an old report would look like the new one.
    before = {it.get("file_name") for it in _list_files(session, settings, required=True)
              if it.get("file_name")}

    created = session.request(
        "POST", f"/v1/account/{_FAMILY}",
        headers=_auth(settings), json={"begin_date": begin, "end_date": fin},
        read_post_ok=True,
    )
    if created.status_code not in (200, 201, 202):
        raise AuthError(f"release_report create -> {created.status_code}: {created.text[:200]}")

    file_name = None
    for _ in range(_MAX_POLLS):
        time.sleep(_POLL_INTERVAL_S)
        files = {it.get("file_name") for it in _list_files(session, settings) if it.get("file_name")}
        new = files - before
        if new:
            file_name = sorted(new)[-1]
            break
    if not file_name:
        raise AuthError("release_report did not become ready (poll timeout)")

    dl = session.request("GET", f"/v1/account/{_FAMILY}/{file_name}", headers=_auth(settings))
    if not dl.ok:
        raise AuthError(f"release_report download -> {dl.status_code}")
    return dl.text


def parse_release_report(account_key: str, currency: str = "ARS") -> Callable[[Response], list]:
    source = f"mp_{account_key}"

    def parse(resp: Response) -> list:
        reader = csv.DictReader(io.StringIO(resp.text), delimiter=";")
        missing = [c for c in ("DATE", "BALANCE_AMOUNT") if c not in (reader.fieldnames or [])]
        if missing:
            raise ConnectorError(f"release_report CSV has no {' or '.join(missing)} column")
        rows = list(reader)
        txns: list[Transaction] = []
        last_balance: float | None = None
        for row in rows:
            date_raw = (row.get("DATE") or "").strip()
            bal = _f(row.get("BALANCE_AMOUNT"))
            # Track running balance only from DATED rows. The CSV ends with a
            # TOTALS row (empty DATE, BALANCE_AMOUNT=0.00) — ignore it so the
            # current balance is the last real movement's balance, not 0.
            if date_raw and bal is not None:
                last_balance = bal
            desc = (row.get("DESCRIPTION") or "").strip()
            sid = (row.get("SOURCE_ID") or "").strip()
            if not date_raw or (not desc and not sid):
                continue  # totals row, or opening/closing balance marker
            credit = _f(row.get("NET_CREDIT_AMOUNT")) or 0.0
            debit = _f(row.get("NET_DEBIT_AMOUNT")) or 0.0
            ext = hashlib.sha1(
                f"{row.get('DATE')}|{sid}|{credit}|{debit}|{bal}".encode()
            ).hexdigest()
            txns.append(Transaction(
                date=(row.get("DATE") or "")[:10],
                description=desc,
                amount=credit - debit,        # credit inbound (+), debit outbound (-)
                currency=currency,
                balance_after=bal,
                source=source,
                external_id=ext,
                raw=dict(row),
            ))
        account = Account(
            id=f"{source}_{currency}", kind="wallet", currency=currency,
            number=source, balance=last_balance, account_type="wallet",
            source=source, raw={"rows": len(txns)},
        )
        return [account, MovementsPage(transactions=txns)]
    return parse


def _no_build(params: dict[str, Any], s: MPSettings) -> RequestSpec:  # pragma: no cover
    raise NotImplementedError("get_account_money is a driver op; build() is not used")


def account_money_op(account_key: str, currency: str = "ARS") -> Operation:
    return Operation(
        name="get_account_money",
        description="MP account-money statement (balance + all movements) via release_report.",
        build=_no_build,
        parse=parse_release_report(account_key, currency),
        transport="api",
        driver=release_report_driver,
    )


def make_registry(account_key: str, currency: str = "ARS") -> dict[str, Operation]:
    op = account_money_op(account_key, currency)
    return {op.name: op}
