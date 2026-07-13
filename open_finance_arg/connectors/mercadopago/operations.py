"""Mercado Pago read-only operations.

get_payments (VERIFIED endpoint /v1/payments/search) is the live op. The parser
signs each payment by comparing payer/collector to the account's own user_id:
  - you are the payer    -> money you SENT       -> negative
  - you are the collector-> money you RECEIVED   -> positive
A factory closes over user_id so parse() stays a pure callable(Response).

get_balance is PROVISIONAL: the exact personal-account balance endpoint and the
completeness of payments/search coverage (internal credits, money sent) are
confirmed by tools/mp_probe.py before this op is added to the live registry.
"""

from __future__ import annotations

from typing import Any, Callable

from open_finance_arg.core.errors import AuthError
from open_finance_arg.core.models import Account, MovementsPage, Transaction
from open_finance_arg.core.operations import Operation, RequestSpec, _num, _safe_json
from open_finance_arg.core.session import Response

from .config import MPSettings


def _auth(s: MPSettings) -> dict[str, str]:
    return {"Authorization": f"Bearer {s.access_token}", "Accept": "application/json"}


# --- payments -------------------------------------------------------------
def _build_payments(params: dict[str, Any], s: MPSettings) -> RequestSpec:
    s.require("access_token")
    qp: dict[str, Any] = {
        "sort": "date_created",
        "criteria": "desc",
        "limit": params.get("limit", 50),
        "offset": params.get("offset", 0),
    }
    if params.get("begin_date") and params.get("end_date"):
        qp["range"] = "date_created"
        qp["begin_date"] = params["begin_date"]
        qp["end_date"] = params["end_date"]
    return RequestSpec("GET", "/v1/payments/search", headers=_auth(s), params=qp)


def _payment_to_txn(p: dict[str, Any], user_id: str) -> Transaction:
    amount = abs(_num(p.get("transaction_amount")) or 0.0)
    collector = str(p.get("collector_id") or "")
    payer = str((p.get("payer") or {}).get("id") or "")
    if user_id and payer == user_id:
        signed = -amount                      # money you sent
    elif user_id and collector == user_id:
        signed = amount                       # money you received
    else:
        # Unknown direction (no user_id, or you're neither side): leave positive
        # and keep payer/collector in raw so the probe/parser can be refined.
        signed = amount
    return Transaction(
        date=(p.get("date_approved") or p.get("date_created") or "")[:10],
        description=(p.get("description") or p.get("payment_method_id")
                     or p.get("operation_type") or "").strip(),
        amount=signed,
        currency=p.get("currency_id") or "",
        voucher=str(p.get("id") or "") or None,
        external_id=str(p.get("id") or "") or None,
        raw=p,
    )


def _payments_parser(user_id: str) -> Callable[[Response], MovementsPage]:
    def parse(resp: Response) -> MovementsPage:
        if not resp.ok:
            raise AuthError(f"payments/search -> {resp.status_code}: {resp.text[:200]}")
        data = _safe_json(resp) or {}
        results = data.get("results") or []
        paging = data.get("paging") or {}
        total = int(paging.get("total", 0) or 0)
        limit = int(paging.get("limit", 0) or 0)
        offset = int(paging.get("offset", 0) or 0)
        return MovementsPage(
            transactions=[_payment_to_txn(p, user_id) for p in results],
            page=(offset // limit) if limit else 0,
            has_more=(offset + limit) < total,
        )
    return parse


def payments_op(user_id: str) -> Operation:
    return Operation(
        name="get_payments",
        description="MP payments (cobros/pagos) for the account, signed by direction.",
        build=_build_payments,
        parse=_payments_parser(user_id),
        transport="api",
    )


# --- balance (PROVISIONAL — confirmed by the coverage probe) --------------
def _build_balance(params: dict[str, Any], s: MPSettings) -> RequestSpec:
    s.require("access_token", "user_id")
    # Candidate endpoint; the probe confirms the real one for personal accounts.
    return RequestSpec(
        "GET", f"/users/{s.user_id}/mercadopago_account/balance", headers=_auth(s)
    )


def _balance_parser(account_key: str, user_id: str) -> Callable[[Response], list[Account]]:
    def parse(resp: Response) -> list[Account]:
        if not resp.ok:
            raise AuthError(f"balance -> {resp.status_code}: {resp.text[:200]}")
        d = _safe_json(resp) or {}
        bal = _num(d.get("available_balance"))
        if bal is None:
            bal = _num(d.get("total_amount"))
        return [Account(
            id=user_id or account_key,
            kind="wallet",
            currency=d.get("currency_id") or "ARS",
            number=user_id or account_key,
            balance=bal,
            account_type="wallet",
            source=f"mp_{account_key}",
            raw=d,
        )]
    return parse


def balance_op(account_key: str, user_id: str) -> Operation:
    return Operation(
        name="get_balance",
        description="MP account balance (PROVISIONAL — endpoint confirmed by probe).",
        build=_build_balance,
        parse=_balance_parser(account_key, user_id),
        transport="api",
    )


def make_registry(user_id: str) -> dict[str, Operation]:
    """Live registry: only the verified payments op until the probe confirms the
    balance endpoint. Add balance_op(...) here after the coverage probe."""
    op = payments_op(user_id)
    return {op.name: op}
