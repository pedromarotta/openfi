"""Normalized result models shared across all connectors.

Plain dataclasses (cheap to serialize to JSON / store in SQLite). New fields are
appended with defaults so existing connector code that constructs these
positionally-by-keyword stays valid.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class AuthState:
    """Whatever a successful login yields. Cookies live on the Session; tokens
    that must be echoed on later calls go here."""

    access_token: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class Account:
    id: str
    kind: str          # rendered type, e.g. "Caja Ahorro dólares" / "wallet" / "brokerage"
    currency: str      # "ARS" / "USD"
    number: str
    alias: str | None = None
    cbu: str | None = None
    balance: float | None = None
    # Galicia dashboard selection metadata: LinkToMovimientos(select_index, select_code).
    select_index: int | None = None
    select_code: str | None = None
    raw: dict[str, Any] = field(default_factory=dict)
    # Multi-connector additions:
    source: str = ""               # connector name, e.g. "galicia", "mp_a", "belo"
    account_type: str = "fiat"     # "fiat" | "crypto" | "wallet" | "brokerage" | "investment"


@dataclass
class Transaction:
    date: str
    description: str
    amount: float
    currency: str
    voucher: str | None = None        # comprobante / nro de operación
    balance_after: float | None = None
    raw: dict[str, Any] = field(default_factory=dict)
    # Multi-connector additions:
    source: str = ""                  # connector name
    external_id: str | None = None    # stable per-source id used for dedupe
    account_id: str | None = None     # which Account (its external_id) this belongs to


@dataclass
class MovementsPage:
    transactions: list[Transaction]
    page: int = 0
    has_more: bool = False


@dataclass
class Holding:
    """A crypto asset (Belo) or investment position (IBKR/Balanz)."""

    source: str
    account_id: str
    symbol: str                       # "BTC", "AAPL", "AL30"
    quantity: float
    asset_class: str = "crypto"       # "crypto" | "equity" | "bond" | "fund" | "cash"
    currency: str = ""                # valuation currency, e.g. "USD" / "ARS"
    avg_cost: float | None = None
    market_price: float | None = None
    market_value: float | None = None
    unrealized_pl: float | None = None
    as_of: str | None = None          # snapshot timestamp/date
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass
class HoldingsSnapshot:
    """The complete set of positions a source holds right now. Unlike a bare list
    of Holding, it can be empty: "holds nothing", so the stored ones are dropped."""

    holdings: list[Holding]
