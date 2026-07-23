"""Binance parse tests — offline, against a synthetic account+prices payload."""

import json

import pytest

from openfi.connectors.binance.operations import parse_holdings
from openfi.core.session import Response

_PAYLOAD = {
    "balances": [
        {"asset": "BTC", "free": "0.5", "locked": "0"},
        {"asset": "ETH", "free": "1.0", "locked": "0.5"},
        {"asset": "USDT", "free": "100", "locked": "0"},
        {"asset": "STONLY", "free": "10", "locked": "0"},   # priced via BTC bridge
        {"asset": "ZERO", "free": "0", "locked": "0"},        # skipped
    ],
    "prices": [
        {"symbol": "BTCUSDT", "price": "60000"},
        {"symbol": "ETHUSDT", "price": "3000"},
        {"symbol": "STONLYBTC", "price": "0.0001"},
    ],
}


def _resp():
    return Response(200, {}, json.dumps(_PAYLOAD), "driver://")


def test_parses_nonzero_balances_valued_in_usdt():
    h = {x.symbol: x for x in parse_holdings(_resp())}
    assert set(h) == {"BTC", "ETH", "USDT", "STONLY"}       # ZERO skipped
    assert h["BTC"].quantity == pytest.approx(0.5)
    assert h["BTC"].market_price == pytest.approx(60000)
    assert h["BTC"].market_value == pytest.approx(30000)
    assert h["ETH"].quantity == pytest.approx(1.5)           # free + locked
    assert h["ETH"].market_value == pytest.approx(4500)
    assert all(x.source == "binance" and x.currency == "USDT" for x in h.values())


def test_stablecoin_valued_at_one():
    usdt = next(x for x in parse_holdings(_resp()) if x.symbol == "USDT")
    assert usdt.market_price == pytest.approx(1.0)
    assert usdt.market_value == pytest.approx(100.0)


def test_btc_bridge_valuation():
    # STONLY has no USDT pair; value via STONLYBTC * BTCUSDT = 0.0001*60000 = 6 -> *10
    stonly = next(x for x in parse_holdings(_resp()) if x.symbol == "STONLY")
    assert stonly.market_value == pytest.approx(60.0)
