"""Read/query-surface tests (list/filter/paginate/summary). Offline, in-memory."""

from openfi.core.models import Account, Holding, Transaction
from openfi.storage import db, repo


def mem():
    return db.connect(":memory:")


def acct(**o):
    base = dict(id="1", kind="wallet", currency="ARS", number="1", source="mp_a",
                account_type="wallet", balance=100.0)
    base.update(o)
    return Account(**base)


def txn(**o):
    base = dict(date="2026-06-01", description="x", amount=-10.0, currency="ARS",
                source="mp_a", external_id="x")
    base.update(o)
    return Transaction(**base)


def test_list_accounts_filters():
    conn = mem()
    repo.upsert_accounts(conn, [
        acct(id="1", source="mp_a", account_type="wallet", currency="ARS"),
        acct(id="2", source="ibkr", account_type="brokerage", currency="USD"),
    ])
    assert len(repo.list_accounts(conn)) == 2
    assert [a.source for a in repo.list_accounts(conn, source="ibkr")] == ["ibkr"]
    assert [a.id for a in repo.list_accounts(conn, account_type="wallet")] == ["1"]


def test_list_transactions_filter_and_paginate():
    conn = mem()
    repo.upsert_transactions(conn, [
        txn(external_id="a", date="2026-06-01", currency="ARS", source="mp_a"),
        txn(external_id="b", date="2026-06-05", currency="USD", source="mp_a"),
        txn(external_id="c", date="2026-06-10", currency="ARS", source="ibkr"),
    ])
    # newest-date first
    assert [t.external_id for t in repo.list_transactions(conn)] == ["c", "b", "a"]
    # currency filter
    ars = repo.list_transactions(conn, currency="ARS")
    assert {t.external_id for t in ars} == {"a", "c"}
    # date window
    win = repo.list_transactions(conn, since="2026-06-04", until="2026-06-06")
    assert [t.external_id for t in win] == ["b"]
    # pagination + count
    assert repo.count_transactions(conn) == 3
    page = repo.list_transactions(conn, limit=1, offset=1)
    assert [t.external_id for t in page] == ["b"]


def test_list_holdings_and_summary():
    conn = mem()
    repo.upsert_accounts(conn, [
        acct(id="1", currency="ARS", balance=1000.0),
        acct(id="2", currency="USD", balance=50.0),
    ])
    repo.upsert_holdings(conn, [
        Holding(source="belo", account_id="u", symbol="BTC", quantity=0.1,
                currency="USD", market_value=6000.0),
        Holding(source="ibkr", account_id="U1", symbol="AAPL", quantity=3,
                currency="USD", market_value=600.0),
    ])
    assert len(repo.list_holdings(conn)) == 2
    assert len(repo.list_holdings(conn, source="belo")) == 1
    s = repo.portfolio_summary(conn)
    assert s["cash_by_currency"] == {"ARS": 1000.0, "USD": 50.0}
    assert s["holdings_value_by_currency"] == {"USD": 6600.0}
    assert s["counts"] == {"accounts": 2, "transactions": 0, "holdings": 2}


def test_connector_status_reports_stale_and_never_synced():
    conn = mem()
    repo.record_sync(conn, "mp_a", "2026-06-01T00:00:00+00:00",
                     "2026-06-01T00:00:05+00:00", "ok", {"transactions": 1})
    now = "2026-06-03T00:00:05+00:00"
    status = {s["source"]: s for s in
              repo.connector_status(conn, now, {"mp_a": 86_400, "galicia": 86_400})}
    assert status["mp_a"]["stale"] is True            # >1 day old
    assert status["mp_a"]["last_ok_sync"] is not None
    assert status["galicia"]["stale"] is True         # never synced
    assert status["galicia"]["age_seconds"] is None


def test_connector_status_needs_login_on_auth_error_only():
    conn = mem()
    # galicia: latest run failed with an auth-type error -> needs re-login
    repo.record_sync(conn, "galicia", "2026-06-01T00:00:00+00:00",
                     "2026-06-01T00:00:01+00:00", "error",
                     error="AuthError: GetSeccionMisCuentas -> 401; session expired.")
    # ibkr: latest run failed transiently -> NOT a re-login case
    repo.record_sync(conn, "ibkr", "2026-06-01T00:00:00+00:00",
                     "2026-06-01T00:00:01+00:00", "error",
                     error="TimeoutError: connection timed out")
    now = "2026-06-01T01:00:00+00:00"
    status = {s["source"]: s for s in
              repo.connector_status(conn, now, {"galicia": 86_400, "ibkr": 86_400})}
    assert status["galicia"]["needs_login"] is True
    assert status["ibkr"]["needs_login"] is False


def test_connector_status_needs_login_false_after_recovery():
    conn = mem()
    # an auth failure followed by a later OK run -> no longer needs login
    repo.record_sync(conn, "galicia", "2026-06-01T00:00:00+00:00",
                     "2026-06-01T00:00:01+00:00", "error", error="AuthError: 401")
    repo.record_sync(conn, "galicia", "2026-06-01T00:10:00+00:00",
                     "2026-06-01T00:10:01+00:00", "ok", {"accounts": 2})
    now = "2026-06-01T01:00:00+00:00"
    status = {s["source"]: s for s in
              repo.connector_status(conn, now, {"galicia": 86_400})}
    assert status["galicia"]["needs_login"] is False


def test_recent_syncs_newest_first():
    conn = mem()
    repo.record_sync(conn, "mp_a", "t1", "t1", "ok")
    repo.record_sync(conn, "mp_a", "t2", "t2", "error", error="boom")
    runs = repo.recent_syncs(conn, "mp_a")
    assert runs[0]["status"] == "error" and runs[1]["status"] == "ok"
