"""Pydantic response models — the public JSON contract apps consume.

These deliberately omit each model's `raw` provider-payload blob and internal
navigation fields (e.g. Galicia's select_index/code); apps get a clean,
connector-agnostic shape. Constructors map from the core dataclasses.
"""

from __future__ import annotations

from pydantic import BaseModel

from open_finance_arg.core.models import Account, Holding, Transaction


class AccountOut(BaseModel):
    source: str
    id: str
    kind: str
    account_type: str
    currency: str
    number: str
    alias: str | None = None
    cbu: str | None = None
    balance: float | None = None

    @classmethod
    def of(cls, a: Account) -> "AccountOut":
        return cls(source=a.source, id=a.id, kind=a.kind, account_type=a.account_type,
                   currency=a.currency, number=a.number, alias=a.alias, cbu=a.cbu,
                   balance=a.balance)


class TransactionOut(BaseModel):
    source: str
    external_id: str | None = None
    account_id: str | None = None
    date: str
    description: str
    amount: float
    currency: str
    balance_after: float | None = None
    voucher: str | None = None

    @classmethod
    def of(cls, t: Transaction) -> "TransactionOut":
        return cls(source=t.source, external_id=t.external_id, account_id=t.account_id,
                   date=t.date, description=t.description, amount=t.amount,
                   currency=t.currency, balance_after=t.balance_after, voucher=t.voucher)


class HoldingOut(BaseModel):
    source: str
    account_id: str
    symbol: str
    asset_class: str
    quantity: float
    currency: str
    avg_cost: float | None = None
    market_price: float | None = None
    market_value: float | None = None
    unrealized_pl: float | None = None
    as_of: str | None = None

    @classmethod
    def of(cls, h: Holding) -> "HoldingOut":
        return cls(source=h.source, account_id=h.account_id, symbol=h.symbol,
                   asset_class=h.asset_class, quantity=h.quantity, currency=h.currency,
                   avg_cost=h.avg_cost, market_price=h.market_price,
                   market_value=h.market_value, unrealized_pl=h.unrealized_pl,
                   as_of=h.as_of)


class Page(BaseModel):
    """A paginated slice. `total` is the full match count (ignores limit/offset)."""

    items: list[TransactionOut]
    total: int
    limit: int
    offset: int


class ConnectorOut(BaseModel):
    name: str
    cadence: str
    staleness_limit_seconds: int
    last_ok_sync: str | None = None
    age_seconds: float | None = None
    stale: bool


class StatusOut(BaseModel):
    source: str
    last_ok_sync: str | None = None
    age_seconds: float | None = None
    staleness_limit_seconds: int
    stale: bool


class SummaryOut(BaseModel):
    cash_by_currency: dict[str, float]
    holdings_value_by_currency: dict[str, float]
    counts: dict[str, int]


class SyncResultOut(BaseModel):
    source: str
    status: str
    counts: dict[str, int]
    n_inserted: int
    error: str | None = None


class HealthOut(BaseModel):
    status: str
    version: str
    connectors: int
    auth: str
