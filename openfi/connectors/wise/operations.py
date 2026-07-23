"""Wise read-only operations — multi-currency balances as fiat Accounts.

Two documented calls (Bearer token):
    GET /v1/profiles                              -> [{id, type}]
    GET /v4/profiles/{id}/balances?types=STANDARD -> [{currency, amount:{value}, ...}]
The driver walks profiles, collects their balances, and bundles them to JSON so
`parse_accounts` stays pure and offline-testable. One Account per (profile,currency).

NOTE: shapes follow Wise's public API docs; confirm against a live token on first
sync (the amount object is handled both as {value,currency} and as a flat number).
"""

from __future__ import annotations

import json
from typing import Any

from openfi.core.errors import ConnectorError
from openfi.core.models import Account
from openfi.core.operations import Operation, RequestSpec
from openfi.core.session import Response, Session

from .config import WiseSettings


def _auth(s: WiseSettings) -> dict[str, str]:
    return {"Authorization": f"Bearer {s.api_token}", "Accept": "application/json"}


def fetch_balances(session: Session, s: WiseSettings, params: dict | None) -> str:
    s.require("api_token")
    prof = session.get(f"{s.base_url}/v1/profiles", headers=_auth(s))
    if not prof.ok:
        raise ConnectorError(f"Wise /v1/profiles -> {prof.status_code}: {prof.text[:200]}")
    profiles = prof.json() or []
    rows: list[dict[str, Any]] = []
    for p in profiles:
        pid = p.get("id")
        if pid is None:
            continue
        bal = session.get(
            f"{s.base_url}/v4/profiles/{pid}/balances?types=STANDARD", headers=_auth(s))
        if not bal.ok:
            continue
        for b in (bal.json() or []):
            rows.append({"profile": pid, "profile_type": p.get("type", ""), **b})
    return json.dumps({"balances": rows})


def _amount(obj: Any) -> float | None:
    """Wise amounts come as {'value': 12.3, 'currency': 'USD'} or a flat number."""
    if isinstance(obj, dict):
        v = obj.get("value")
        return float(v) if v is not None else None
    if isinstance(obj, (int, float)):
        return float(obj)
    return None


def parse_accounts(resp: Response) -> list[Account]:
    try:
        data = json.loads(resp.text)
    except Exception as e:
        raise ConnectorError(f"Wise payload was not JSON ({e}).")
    out: list[Account] = []
    for b in data.get("balances", []):
        currency = (b.get("currency") or (b.get("amount") or {}).get("currency") or "").upper()
        if not currency:
            continue
        bal = _amount(b.get("amount"))
        pid = b.get("profile", "")
        out.append(Account(
            id=f"{pid}:{currency}",
            kind=f"Wise {b.get('profile_type', '')} {currency}".strip(),
            currency=currency,
            number=str(b.get("id", "")),
            balance=bal,
            source="wise",
            account_type="fiat",
            raw=b,
        ))
    return out


def _no_build(params: dict[str, Any], s: WiseSettings) -> RequestSpec:  # pragma: no cover
    raise NotImplementedError("wise get_balances is driver-based; build() is unused")


def balances_op() -> Operation:
    return Operation(
        name="get_balances",
        description="Wise multi-currency balances as fiat accounts.",
        build=_no_build,
        parse=parse_accounts,
        driver=fetch_balances,
    )


def make_registry() -> dict[str, Operation]:
    op = balances_op()
    return {op.name: op}
