"""Storage layer tests — idempotent upserts, freshness primitives. Offline."""

from open_finance_arg.core.models import Account, Holding, Transaction
from open_finance_arg.storage import db, repo


def mem():
    return db.connect(":memory:")


def acct(**o):
    base = dict(id="1", kind="wallet", currency="ARS", number="1", source="mp_a",
                account_type="wallet", balance=100.0)
    base.update(o)
    return Account(**base)


def txn(**o):
    base = dict(date="2026-06-01", description="x", amount=-10.0, currency="ARS",
                source="mp_a", external_id=None)
    base.update(o)
    return Transaction(**base)


def test_upsert_accounts_idempotent_updates_not_duplicates():
    conn = mem()
    repo.upsert_accounts(conn, [acct(balance=100.0)])
    repo.upsert_accounts(conn, [acct(balance=250.0)])   # same PK, new balance
    rows = conn.execute("SELECT balance FROM accounts").fetchall()
    assert len(rows) == 1
    assert rows[0]["balance"] == 250.0


def test_upsert_transactions_insert_or_ignore_returns_inserted():
    conn = mem()
    t1, t2 = txn(external_id="a"), txn(external_id="b")
    inserted = repo.upsert_transactions(conn, [t1, t2])
    assert len(inserted) == 2
    again = repo.upsert_transactions(conn, [t1, t2])   # dupes ignored
    assert again == []
    assert conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0] == 2


def test_upsert_transactions_requires_external_id():
    conn = mem()
    import pytest
    with pytest.raises(ValueError):
        repo.upsert_transactions(conn, [txn(external_id=None)])


def test_upsert_holdings_snapshot():
    conn = mem()
    h = Holding(source="belo", account_id="u1", symbol="BTC", quantity=0.5,
                market_value=20000.0)
    repo.upsert_holdings(conn, [h])
    repo.upsert_holdings(conn, [Holding(source="belo", account_id="u1", symbol="BTC",
                                        quantity=0.6, market_value=24000.0)])
    rows = conn.execute("SELECT quantity, market_value FROM holdings").fetchall()
    assert len(rows) == 1 and rows[0]["quantity"] == 0.6


def test_replace_holdings_drops_sold_out_positions():
    conn = mem()
    repo.upsert_holdings(conn, [
        Holding(source="ibkr", account_id="U1", symbol="AAPL", quantity=10),
        Holding(source="ibkr", account_id="U1", symbol="NKE", quantity=5),
    ])
    # next snapshot no longer holds NKE; a plain upsert would leave it lingering.
    repo.replace_holdings(conn, "ibkr", [
        Holding(source="ibkr", account_id="U1", symbol="AAPL", quantity=12),
    ])
    rows = {r["symbol"]: r["quantity"]
            for r in conn.execute("SELECT symbol, quantity FROM holdings")}
    assert rows == {"AAPL": 12}      # NKE gone, AAPL updated


def test_replace_holdings_is_source_scoped():
    conn = mem()
    repo.upsert_holdings(conn, [Holding(source="belo", account_id="b", symbol="BTC", quantity=1)])
    repo.replace_holdings(conn, "ibkr", [Holding(source="ibkr", account_id="U1", symbol="AAPL", quantity=3)])
    syms = {r["symbol"] for r in conn.execute("SELECT symbol FROM holdings")}
    assert syms == {"BTC", "AAPL"}   # belo untouched by an ibkr replace


def test_new_transactions_since_uses_ingestion_time():
    conn = mem()
    repo.upsert_transactions(conn, [txn(external_id="a")], now="2026-06-01T00:00:00+00:00")
    repo.upsert_transactions(conn, [txn(external_id="b")], now="2026-06-05T00:00:00+00:00")
    after = repo.new_transactions_since(conn, "2026-06-03T00:00:00+00:00")
    assert [t.external_id for t in after] == ["b"]
    assert len(repo.new_transactions_since(conn, "2026-05-01T00:00:00+00:00")) == 2


def test_last_ok_sync_and_staleness():
    conn = mem()
    repo.record_sync(conn, "mp_a", "2026-06-01T00:00:00+00:00",
                     "2026-06-01T00:00:05+00:00", "ok", {"transactions": 3})
    repo.record_sync(conn, "mp_a", "2026-06-02T00:00:00+00:00",
                     "2026-06-02T00:00:05+00:00", "error", error="boom")
    # last OK ignores the later error run
    assert repo.last_ok_sync(conn, "mp_a") == "2026-06-01T00:00:05+00:00"
    # 2 days later with a 1-day limit -> stale; galicia never synced -> stale w/ age None
    now = "2026-06-03T00:00:05+00:00"
    stale = repo.stale_connectors(conn, now, {"mp_a": 86_400, "galicia": 86_400})
    by = {s: (last, age) for s, last, age, _ in stale}
    assert "mp_a" in by and by["mp_a"][1] > 86_400
    assert "galicia" in by and by["galicia"][0] is None and by["galicia"][1] is None
