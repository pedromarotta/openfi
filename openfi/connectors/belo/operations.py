"""Belo read-only operations — crypto holdings.

get_holdings is browser-transport: the connector's Playwright driver logs in and
intercepts the holdings response (JSON preferred); this parser maps it to crypto
`Holding`s. The response SHAPE IS INFERRED (Belo has no public API) — the parser
is tolerant of several key names and the fixture is synthetic until a real
(redacted) capture exists. Confirm/adjust field names after the first capture.

Crypto quantities can have many decimals; we parse as float to match the model
and SQLite REAL (enough precision for display/tracking). Switch to Decimal later
if exact satoshi-level accounting is needed.
"""

from __future__ import annotations

import json
from typing import Any

from openfi.core.errors import ConnectorError
from openfi.core.models import Holding, Transaction
from openfi.core.operations import Operation, RequestSpec
from openfi.core.session import Response

from .config import BeloSettings
from .email_parser import parse_operation_email

_ACCOUNT_ID = "belo"        # single wallet


def _f(v: Any) -> float | None:
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).replace(",", "").strip())
    except ValueError:
        return None


def _first(d: dict, *keys: str):
    for k in keys:
        if k in d and d[k] not in (None, ""):
            return d[k]
    return None


def parse_holdings(resp: Response) -> list[Holding]:
    try:
        data = json.loads(resp.text)
    except Exception as e:
        raise ConnectorError(f"Belo holdings: response was not JSON ({e}); "
                             f"the scrape may have returned a login/HTML page.")
    if isinstance(data, dict):
        items = (data.get("balances") or data.get("wallets") or data.get("assets")
                 or data.get("holdings") or [])
    else:
        items = data if isinstance(data, list) else []

    out: list[Holding] = []
    for it in items:
        if not isinstance(it, dict):
            continue
        symbol = _first(it, "asset", "ticker", "symbol", "currency", "code")
        if not symbol:
            continue
        qty = _f(_first(it, "amount", "balance", "quantity", "available"))
        val = it.get("valuation") if isinstance(it.get("valuation"), dict) else {}
        price = it.get("price") if isinstance(it.get("price"), dict) else {}
        currency = (_first(val, "currency") or _first(it, "valuation_currency", "fiat")
                    or "ARS")
        market_value = _f(_first(val, "amount", "value")) if val else _f(
            _first(it, "valuation_amount", "fiat_value", "value"))
        market_price = _f(_first(price, "amount", "value")) if price else _f(
            _first(it, "price_amount", "unit_price"))
        out.append(Holding(
            source="belo",
            account_id=_ACCOUNT_ID,
            symbol=str(symbol).upper(),
            quantity=qty or 0.0,
            asset_class="crypto",
            currency=currency,
            market_price=market_price,
            market_value=market_value,
            raw=it,
        ))
    return out


def _no_build(params: dict[str, Any], s: BeloSettings) -> RequestSpec:  # pragma: no cover
    raise NotImplementedError("get_holdings is browser-driven; build() is not used")


def holdings_op() -> Operation:
    return Operation(
        name="get_holdings",
        description="Belo crypto holdings (browser-scraped; per-asset balances).",
        build=_no_build,
        parse=parse_holdings,
        transport="browser",
    )


# ---------------------------------------------------------------------------
# Email channel — the SHIPPED Belo path. Belo emails a receipt per operation;
# the driver fetches them over IMAP and this maps them to Transactions. (The API
# path is blocked by PairIP + root detection — see memory belo-native-app-only.)
# ---------------------------------------------------------------------------
def parse_transactions(resp: Response) -> list[Transaction]:
    try:
        msgs = json.loads(resp.text)
    except Exception as e:
        raise ConnectorError(f"Belo email payload was not JSON ({e}).")
    if not isinstance(msgs, list):
        raise ConnectorError("Belo email payload must be a JSON list of messages.")
    return [t for m in msgs if isinstance(m, dict) and (t := parse_operation_email(m))]


def transactions_op() -> Operation:
    from .email_fetch import fetch_raw
    return Operation(
        name="get_transactions",
        description="Belo transactions reconstructed from transaction@belo.app receipt emails (IMAP).",
        build=_no_build,
        parse=parse_transactions,
        driver=fetch_raw,
    )


def make_registry() -> dict[str, Operation]:
    op = transactions_op()
    return {op.name: op}
