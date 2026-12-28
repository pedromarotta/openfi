"""Mercado Pago build/parse tests — offline, against redacted fixtures.

The balance op is provisional (endpoint confirmed by tools/mp_probe.py); its test
locks the parser shape we expect, to be reconfirmed against a real response.
"""

import json
from pathlib import Path

import pytest

from openfi.connectors.mercadopago.config import MPSettings, load_settings
from openfi.connectors.mercadopago import operations as mp
from openfi.connectors.mercadopago import reports as mpr
from openfi.core.errors import ConnectorError
from openfi.core.models import Account, MovementsPage
from openfi.core.session import Response

FIXTURES = Path(__file__).parent / "fixtures" / "mp"


def _resp(name: str) -> Response:
    return Response(200, {}, (FIXTURES / name).read_text(encoding="utf-8"), "x")


def _settings(**o) -> MPSettings:
    base = dict(access_token="TESTTOKEN", user_id="111", account_key="a")
    base.update(o)
    return MPSettings(**base)


# --- build ----------------------------------------------------------------
def test_build_payments_auth_and_params():
    spec = mp._build_payments({"limit": 10, "begin_date": "2026-01-01T00:00:00.000-03:00",
                               "end_date": "2026-06-01T00:00:00.000-03:00"}, _settings())
    assert spec.method == "GET" and spec.path == "/v1/payments/search"
    assert spec.headers["Authorization"] == "Bearer TESTTOKEN"
    assert spec.params["range"] == "date_created"
    assert spec.params["limit"] == 10


def test_build_payments_requires_token():
    with pytest.raises(ValueError):
        mp._build_payments({}, _settings(access_token=""))


# --- payments parse: direction signing ------------------------------------
def test_payments_signed_by_direction_for_account_A():
    page = mp.payments_op(user_id="111").parse(_resp("payments_search.json"))
    assert len(page.transactions) == 2
    sent, received = page.transactions
    # account 111 is payer on the first -> money sent -> negative
    assert sent.amount == pytest.approx(-4500.0)
    assert sent.external_id == "100000000001"
    assert sent.currency == "ARS"
    # account 111 is collector on the second -> received -> positive
    assert received.amount == pytest.approx(12000.5)
    assert received.external_id == "100000000002"
    assert page.has_more is False


def test_two_account_isolation_flips_sign():
    # Same fixture, but viewed as account 222 (collector on txn 1) -> that txn is
    # now money RECEIVED -> positive. Proves per-account direction signing.
    page = mp.payments_op(user_id="222").parse(_resp("payments_search.json"))
    assert page.transactions[0].amount == pytest.approx(4500.0)


def test_payments_dedupe_key_is_payment_id():
    page = mp.payments_op(user_id="111").parse(_resp("payments_search.json"))
    ids = {t.external_id for t in page.transactions}
    assert ids == {"100000000001", "100000000002"}


# --- balance parse (provisional) ------------------------------------------
def test_balance_parses_to_account():
    accounts = mp.balance_op("a", "111").parse(_resp("account_balance.json"))
    assert len(accounts) == 1
    a = accounts[0]
    assert a.balance == pytest.approx(15000.75)
    assert a.currency == "ARS"
    assert a.account_type == "wallet"
    assert a.source == "mp_a"


# --- account-money report (release_report CSV) ----------------------------
def _csv_resp() -> Response:
    text = (FIXTURES / "release_report.csv").read_text(encoding="utf-8")
    return Response(200, {}, text, "driver://")


def test_release_report_parses_balance_and_signed_movements():
    out = mpr.parse_release_report("a")(_csv_resp())
    account = next(o for o in out if isinstance(o, Account))
    page = next(o for o in out if isinstance(o, MovementsPage))
    # latest BALANCE_AMOUNT row -> current balance; opening row is not a movement
    assert account.balance == pytest.approx(1000.0)
    assert account.currency == "ARS" and account.account_type == "wallet"
    assert account.source == "mp_a"
    assert len(page.transactions) == 3          # opening-balance marker skipped
    pay, reserve, withdrawal = page.transactions
    assert pay.amount == pytest.approx(500.0)    # credit inbound
    assert reserve.amount == pytest.approx(-300.0)  # debit OUTBOUND
    assert withdrawal.amount == pytest.approx(-200.0)
    assert withdrawal.balance_after == pytest.approx(1000.0)
    assert all(t.external_id for t in page.transactions)   # hashed, dedupe-able


def test_release_report_external_ids_unique():
    page = next(o for o in mpr.parse_release_report("a")(_csv_resp())
                if isinstance(o, MovementsPage))
    ids = [t.external_id for t in page.transactions]
    assert len(set(ids)) == len(ids)


class _ReportSession:
    """Answers the report list from `lists`, in order; records what was asked."""

    def __init__(self, *lists):
        self.lists, self.calls = list(lists), []

    def request(self, method, path, **kw):
        self.calls.append((method, path.rsplit("/", 1)[-1]))
        if path.endswith("/list"):
            status, files = self.lists.pop(0)
            return Response(status, {}, json.dumps([{"file_name": f} for f in files]), path)
        return Response(200, {}, path, path)


def test_no_report_is_created_if_the_existing_ones_are_unknown():
    session = _ReportSession((500, []), (200, ["old-2025-01.csv"]))
    with pytest.raises(ConnectorError, match="list -> 500"):
        mpr.release_report_driver(session, _settings(), None)
    assert session.calls == [("GET", "list")]


def test_a_failed_poll_is_tried_again(monkeypatch):
    monkeypatch.setattr(mpr.time, "sleep", lambda s: None)
    old, new = "old-2025-01.csv", "new-2026.csv"
    session = _ReportSession((200, [old]), (500, []), (200, [old]), (200, [old, new]))
    assert mpr.release_report_driver(session, _settings(), None).endswith(new)


# --- guard: report POST is a declared read export -------------------------
def test_guard_allows_report_post_and_blocks_real_writes():
    from openfi.core import guard
    from openfi.core.errors import WriteGuardError
    # report generation POST is whitelisted (read export)
    guard.check("POST", "/v1/account/release_report", read_only=True)
    # but a real money POST is still blocked
    with pytest.raises(WriteGuardError):
        guard.check("POST", "/v1/payments", read_only=True, read_post_ok=True)


# --- settings -------------------------------------------------------------
def test_load_settings_reads_prefixed_env(monkeypatch):
    monkeypatch.setenv("MP_B_ACCESS_TOKEN", "tok-b")
    monkeypatch.setenv("MP_B_USER_ID", "999")
    s = load_settings("b")
    assert s.access_token == "tok-b" and s.user_id == "999"
    assert s.backend == "httpx"
    assert s.account_key == "b"
