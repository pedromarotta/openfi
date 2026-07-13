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

from open_finance_arg.core.errors import ConnectorError
from open_finance_arg.core.models import Holding
from open_finance_arg.core.operations import Operation, RequestSpec
from open_finance_arg.core.session import Response

from .config import BeloSettings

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


def make_registry() -> dict[str, Operation]:
    op = holdings_op()
    return {op.name: op}
