"""Belo parse tests — offline, against the synthetic holdings fixture.

Shape is inferred (no public API); these lock the parser contract to be
reconfirmed against a real redacted capture.
"""

from pathlib import Path

import pytest

from open_finance_arg.connectors.belo import operations as belo
from open_finance_arg.core.errors import ConnectorError
from open_finance_arg.core.models import Holding
from open_finance_arg.core.session import Response

FIXTURES = Path(__file__).parent / "fixtures" / "belo"


def _resp(name: str) -> Response:
    return Response(200, {}, (FIXTURES / name).read_text(encoding="utf-8"), "driver://")


def test_parse_holdings_to_crypto_holdings():
    holdings = belo.parse_holdings(_resp("holdings.json"))
    assert len(holdings) == 2
    assert all(isinstance(h, Holding) for h in holdings)
    usdt = next(h for h in holdings if h.symbol == "USDT")
    assert usdt.quantity == pytest.approx(1234.56)
    assert usdt.market_value == pytest.approx(1479263.32)
    assert usdt.market_price == pytest.approx(1198.50)
    assert usdt.currency == "ARS"
    assert usdt.asset_class == "crypto"
    assert usdt.source == "belo" and usdt.account_id == "belo"
    btc = next(h for h in holdings if h.symbol == "BTC")
    assert btc.quantity == pytest.approx(0.0125)


def test_parse_holdings_tolerates_list_shape():
    # parser should accept a bare list too (alt shape)
    r = Response(200, {}, '[{"ticker":"ETH","balance":"2.5"}]', "x")
    out = belo.parse_holdings(r)
    assert out[0].symbol == "ETH" and out[0].quantity == pytest.approx(2.5)


def test_parse_holdings_raises_on_html_login_page():
    r = Response(200, {}, "<!DOCTYPE html><html>login</html>", "x")
    with pytest.raises(ConnectorError):
        belo.parse_holdings(r)


def test_holdings_op_is_browser_transport():
    op = belo.holdings_op()
    assert op.transport == "browser" and op.read_only is True
    with pytest.raises(NotImplementedError):
        op.build({}, None)
