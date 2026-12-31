"""IBKR Flex parse tests — offline, against redacted XML fixtures."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from openfi.connectors.ibkr import operations as ibkr
from openfi.connectors.ibkr.config import IBKRSettings
from openfi.core.errors import AuthError
from openfi.core.models import Account, Holding, Transaction
from openfi.core.session import Response

FIXTURES = Path(__file__).parent / "fixtures" / "ibkr"


def _xml(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


# --- SendRequest ----------------------------------------------------------
def test_parse_send_request():
    ref, url = ibkr._parse_send_request(_xml("send_request.xml"))
    assert ref == "1234567890"
    assert url.endswith("/FlexWebService/GetStatement")


def test_send_request_failure_raises():
    bad = ('<FlexStatementResponse><Status>Fail</Status>'
           '<ErrorCode>1015</ErrorCode><ErrorMessage>token invalid</ErrorMessage>'
           '</FlexStatementResponse>')
    with pytest.raises(AuthError):
        ibkr._parse_send_request(bad)


# --- statement readiness --------------------------------------------------
def test_statement_state_ready_vs_in_progress():
    assert ibkr._statement_state(_xml("statement.xml")) == "ready"
    assert ibkr._statement_state(_xml("statement_busy.xml")) == "in_progress"


def test_statement_state_hard_error_raises():
    # 1020 (validation failure) is NOT retryable
    bad = ('<FlexStatementResponse><Status>Fail</Status>'
           '<ErrorCode>1020</ErrorCode><ErrorMessage>invalid request</ErrorMessage>'
           '</FlexStatementResponse>')
    with pytest.raises(AuthError):
        ibkr._statement_state(bad)


# --- driver ---------------------------------------------------------------
def _error(code):
    return f"<FlexStatementResponse><Status>Warn</Status><ErrorCode>{code}</ErrorCode></FlexStatementResponse>"


@pytest.fixture
def drive(monkeypatch):
    """Run the driver against canned replies; returns (statement, seconds slept)."""
    def _drive(*replies):
        slept = []
        monkeypatch.setattr(ibkr.time, "sleep", slept.append)
        queue = iter(replies)
        session = SimpleNamespace(request=lambda *a, **kw: Response(200, {}, next(queue), ""))
        settings = IBKRSettings(base_url="https://ib.test", flex_token="t", query_id="q")
        return ibkr.flex_statement_driver(session, settings, None), slept
    return _drive


@pytest.mark.parametrize("code", ["1001", "1004", "1005", "1006", "1007", "1008",
                                  "1009", "1018", "1019", "1021"])
def test_driver_retries_when_flex_says_try_again(drive, code):
    send, ready = _xml("send_request.xml"), _xml("statement.xml")
    assert drive(_error(code), send, _error(code), ready)[0] == ready


@pytest.mark.parametrize("code", ["1012", "1015", "1020"])
def test_driver_does_not_retry_hard_errors(drive, code):
    with pytest.raises(AuthError, match=code):
        drive(_error(code))
    with pytest.raises(AuthError, match=code):
        drive(_xml("send_request.xml"), _error(code))


def test_slow_statement_stays_within_10_requests_per_minute(drive):
    polls = [_error("1019")] * 11
    _, slept = drive(_xml("send_request.xml"), *polls, _xml("statement.xml"))
    # slept[0] is before SendRequest; the 11th request goes out after 9 poll waits
    assert sum(slept[1:10]) >= 60


# --- statement parse ------------------------------------------------------
def test_parse_flex_positions_trades_cash():
    out = ibkr.parse_flex(Response(200, {}, _xml("statement.xml"), "driver://"))
    holdings = [m for m in out if isinstance(m, Holding)]
    txns = [m for m in out if isinstance(m, Transaction)]
    accounts = [m for m in out if isinstance(m, Account)]

    # positions
    assert {h.symbol for h in holdings} == {"AAPL", "GD30"}
    aapl = next(h for h in holdings if h.symbol == "AAPL")
    assert aapl.quantity == pytest.approx(10.0)
    assert aapl.market_value == pytest.approx(1900.0)
    assert aapl.unrealized_pl == pytest.approx(400.0)
    assert aapl.avg_cost == pytest.approx(150.0)
    assert aapl.asset_class == "equity"
    assert aapl.as_of == "2026-01-31"
    assert aapl.source == "ibkr"
    assert next(h for h in holdings if h.symbol == "GD30").asset_class == "bond"

    # trade (signed netCash) + cash transaction
    trade = next(t for t in txns if t.external_id == "111222")
    assert trade.amount == pytest.approx(-1500.0)
    assert trade.voucher == "999"
    assert trade.date == "2026-01-15"
    assert trade.description == "BUY AAPL"
    div = next(t for t in txns if t.external_id == "333444")
    assert div.amount == pytest.approx(12.34)
    assert div.date == "2026-01-20"

    # cash account — BASE_SUMMARY skipped
    assert len(accounts) == 1
    assert accounts[0].currency == "USD"
    assert accounts[0].balance == pytest.approx(2500.75)
    assert accounts[0].account_type == "investment"


@pytest.mark.parametrize("raw,expected", [
    ("20260401", "2026-04-01"),              # default yyyymmdd
    ("2026-04-01", "2026-04-01"),            # yyyy-mm-dd
    ("20260401;202000", "2026-04-01"),       # yyyymmdd with ;time
    ("01/04/26", "2026-04-01"),              # dd/MM/yy (European, = 1 Apr 2026)
    ("01/04/26;202000", "2026-04-01"),       # dd/MM/yy with ;time (the real case)
    ("01/04/2026", "2026-04-01"),            # dd/MM/yyyy
    ("", ""),
    (None, ""),
])
def test_flex_date_handles_both_formats(raw, expected):
    assert ibkr._flex_date(raw) == expected


def test_flex_op_is_driver():
    op = ibkr.flex_op()
    assert op.transport == "api" and op.driver is not None
    with pytest.raises(NotImplementedError):
        op.build({}, None)


# --- backfill windows -----------------------------------------------------
from datetime import date


def test_backfill_windows_under_a_year_is_single():
    w = ibkr.backfill_windows(date(2024, 12, 20), date(2025, 6, 1))
    assert w == [("20241220", "20250601")]


def test_backfill_windows_splits_multi_year_with_overlap():
    # ~18 months -> 2 windows, each <= 365 days, second overlaps the first.
    w = ibkr.backfill_windows(date(2024, 12, 20), date(2026, 6, 22),
                              window_days=365, overlap_days=5)
    assert len(w) == 2
    assert w[0] == ("20241220", "20251219")          # 365 days
    assert w[1][0] == "20251215"                      # 5-day overlap back from 20th
    assert w[1][1] == "20260622"
    # every window is within the 365-day cap
    for fd, td in w:
        span = (date(int(td[:4]), int(td[4:6]), int(td[6:]))
                - date(int(fd[:4]), int(fd[4:6]), int(fd[6:]))).days
        assert span <= 365
