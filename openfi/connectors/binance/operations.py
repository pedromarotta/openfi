"""Binance read-only Spot operations — balances as crypto Holdings, valued in USDT.

Signed `GET /api/v3/account` returns per-asset free+locked; public
`GET /api/v3/ticker/price` values each asset in USDT. The driver bundles both into
one JSON payload so `parse_holdings` stays pure and unit-tests offline against a
saved fixture. Amounts are dot-decimal (float), fine for display/tracking.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from typing import Any

from openfi.core.errors import ConnectorError
from openfi.core.models import Holding
from openfi.core.operations import Operation, RequestSpec
from openfi.core.session import Response, Session

from .config import BinanceSettings

# Assets treated as ~1 USDT for valuation (avoids needing a self-price).
_STABLES = {"USDT", "USDC", "BUSD", "FDUSD", "TUSD", "DAI", "USDP"}


def _sign(secret: str, query: str) -> str:
    return hmac.new(secret.encode(), query.encode(), hashlib.sha256).hexdigest()


def fetch_balances(session: Session, s: BinanceSettings, params: dict | None) -> str:
    """Signed account read + public price list, bundled to JSON for parse()."""
    s.require("api_key", "api_secret")
    ts = int(time.time() * 1000)
    query = f"recvWindow={s.recv_window}&timestamp={ts}"
    sig = _sign(s.api_secret, query)
    headers = {"X-MBX-APIKEY": s.api_key}
    acct = session.get(f"{s.base_url}/api/v3/account?{query}&signature={sig}",
                       headers=headers)
    if not acct.ok:
        raise ConnectorError(f"Binance /account -> {acct.status_code}: {acct.text[:200]}")
    prices = session.get(f"{s.base_url}/api/v3/ticker/price")
    return json.dumps({
        "balances": (acct.json() or {}).get("balances", []),
        "prices": prices.json() if prices.ok else [],
    })


def _value(asset: str, qty: float, prices: dict[str, float]) -> tuple[float | None, float | None]:
    if asset in _STABLES:
        return 1.0, qty
    p = prices.get(f"{asset}USDT")
    if p is None:                                   # bridge through BTC if needed
        via, btc = prices.get(f"{asset}BTC"), prices.get("BTCUSDT")
        if via and btc:
            p = via * btc
    return (p, qty * p) if p else (None, None)


def parse_holdings(resp: Response) -> list[Holding]:
    try:
        data = json.loads(resp.text)
    except Exception as e:
        raise ConnectorError(f"Binance payload was not JSON ({e}).")
    prices: dict[str, float] = {}
    for row in data.get("prices", []):
        try:
            prices[row["symbol"]] = float(row["price"])
        except (KeyError, TypeError, ValueError):
            continue

    out: list[Holding] = []
    for b in data.get("balances", []):
        try:
            qty = float(b.get("free", 0) or 0) + float(b.get("locked", 0) or 0)
        except (TypeError, ValueError):
            continue
        if qty <= 0:
            continue
        asset = str(b.get("asset", "")).upper()
        price, value = _value(asset, qty, prices)
        out.append(Holding(
            source="binance",
            account_id="spot",
            symbol=asset,
            quantity=qty,
            asset_class="crypto",
            currency="USDT",
            market_price=price,
            market_value=value,
            raw=b,
        ))
    return out


def _no_build(params: dict[str, Any], s: BinanceSettings) -> RequestSpec:  # pragma: no cover
    raise NotImplementedError("binance get_balances is driver-based; build() is unused")


def balances_op() -> Operation:
    return Operation(
        name="get_balances",
        description="Binance Spot balances as crypto holdings, valued in USDT.",
        build=_no_build,
        parse=parse_holdings,
        driver=fetch_balances,
    )


def make_registry() -> dict[str, Operation]:
    op = balances_op()
    return {op.name: op}
