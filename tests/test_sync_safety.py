"""A sync must not lose movements, keep sold positions or wipe data on a failure.
Synthetic data, in-memory databases."""

import hashlib

import pytest

from openfi.connectors.ibkr import operations as ibkr
from openfi.connectors.mercadopago.reports import parse_release_report
from openfi.core.errors import AuthError, ConnectorError
from openfi.core.models import Account, Holding, HoldingsSnapshot, Transaction
from openfi.core.operations import Operation, RequestSpec
from openfi.core.registry import ConnectorSpec
from openfi.core.session import Response
from openfi.storage import db, repo
from openfi.sync import orchestrator
from openfi.sync.orchestrator import persist


@pytest.fixture
def conn():
    c = db.connect(":memory:")
    yield c
    c.close()


def coffee(account_id=None):
    return Transaction(date="01/06/2026", description="Coffee", amount=-10.0, currency="ARS",
                       balance_after=5.0, account_id=account_id)


OLD_KEY = hashlib.sha1(b"s|01/06/2026|-10.0|Coffee|5.0").hexdigest()


def keys(conn):
    return [r[0] for r in conn.execute("SELECT external_id FROM transactions ORDER BY rowid")]


def symbols(conn):
    return {r[0] for r in conn.execute("SELECT symbol FROM holdings")}


def holding(symbol, quantity=1.0):
    return Holding(source="s", account_id="A", symbol=symbol, quantity=quantity)


# --- fallback key ----------------------------------------------------------
def test_two_identical_movements_are_two_rows(conn):
    persist(conn, "s", [[coffee(), coffee()]])
    assert len(keys(conn)) == 2
    _, again = persist(conn, "s", [[coffee(), coffee()]])
    assert again == [] and len(keys(conn)) == 2


def test_the_same_movement_in_two_accounts_is_two_rows(conn):
    persist(conn, "s", [[coffee("A"), coffee("B")]])
    assert len(keys(conn)) == 2
    assert persist(conn, "s", [[coffee("A"), coffee("B")]])[1] == []


def test_the_same_row_in_two_results_is_one_row(conn):
    persist(conn, "s", [[coffee()], [coffee()]])        # e.g. overlapping pages
    assert len(keys(conn)) == 1


def test_key_without_account_or_repeat_has_not_changed(conn):
    persist(conn, "s", [[coffee()]])
    assert keys(conn) == [OLD_KEY]


def test_database_with_old_keys_gets_no_duplicates(conn):
    old = coffee("A")
    old.source, old.external_id, old.date = "s", OLD_KEY, "2026-06-01"
    repo.upsert_transactions(conn, [old])
    conn.commit()
    assert persist(conn, "s", [[coffee("A")]])[1] == []
    # Account B's copy was dropped by the old key: now it comes in, once.
    assert [t.account_id for t in persist(conn, "s", [[coffee("A"), coffee("B")]])[1]] == ["B"]
    assert persist(conn, "s", [[coffee("A"), coffee("B")]])[1] == []


# --- empty holdings ---------------------------------------------------------
def test_empty_snapshot_drops_sold_positions(conn):
    persist(conn, "s", [[holding("X")]])
    persist(conn, "s", [[]])
    assert symbols(conn) == {"X"}               # an empty list says nothing about holdings
    persist(conn, "s", [HoldingsSnapshot([])])
    assert symbols(conn) == set()
    persist(conn, "s", [HoldingsSnapshot([holding("Y")])])
    assert symbols(conn) == {"Y"}


@pytest.mark.parametrize("body,expected", [
    ("<OpenPositions/>", [HoldingsSnapshot([])]),
    ("<OpenPositions></OpenPositions><Trades/>", [HoldingsSnapshot([])]),
    ("<Trades/>", []),
])
def test_ibkr_tells_empty_positions_from_a_missing_section(body, expected):
    xml = (f"<FlexQueryResponse><FlexStatements><FlexStatement>{body}"
           "</FlexStatement></FlexStatements></FlexQueryResponse>")
    assert ibkr.parse_flex(Response(200, {}, xml, "x")) == expected


# --- all or nothing ---------------------------------------------------------
def test_failed_persist_leaves_everything_as_it_was(conn):
    account = dict(id="A", kind="k", currency="ARS", number="A")
    persist(conn, "s", [[Account(**account, balance=1.0), coffee(), holding("X"), holding("Y")]])
    bad = [Account(**account, balance=2.0),
           Transaction(date="2026-06-02", description="new", amount=1.0, currency="ARS"),
           holding("Z"), holding(None)]
    result = orchestrator.sync_one(conn, spec(lambda: bad))
    assert result.status == "error"
    assert repo.list_accounts(conn)[0].balance == 1.0
    assert keys(conn) == [OLD_KEY]
    assert symbols(conn) == {"X", "Y"}
    assert [r["status"] for r in repo.recent_syncs(conn, "s")] == ["error"]


# --- one operation failing ---------------------------------------------------
def spec(*results, build_session=lambda s: None):
    """A connector with one operation per result; each result is called to get it."""
    ops = {f"op{i}": Operation(name=f"op{i}", description="", build=None, transport="browser",
                               parse=lambda resp, r=r: r())
           for i, r in enumerate(results)}
    return ConnectorSpec(name="s", load_settings=lambda: None, build_session=build_session,
                         registry=ops, browser_runner=lambda settings, op, params: "")


def boom():
    raise ConnectorError("boom")


def test_what_worked_is_saved_when_another_operation_fails(conn):
    new = []
    result = orchestrator.sync_one(
        conn, spec(lambda: [Account(id="A", kind="k", currency="ARS", number="A")], boom,
                   lambda: [coffee()], lambda: 1 / 0),
        on_new=lambda source, txns: new.extend(txns))
    assert result.status == "error"
    assert result.error == "ConnectorError: boom; ZeroDivisionError: division by zero"
    assert len(repo.list_accounts(conn)) == 1 and len(keys(conn)) == 1
    assert [t.description for t in new] == ["Coffee"]
    run = repo.recent_syncs(conn, "s")[0]
    assert run["status"] == "error" and run["error"] == result.error


def test_holdings_of_a_failed_operation_are_not_wiped(conn):
    persist(conn, "s", [[holding("X"), holding("Y")]])
    orchestrator.sync_one(conn, spec(lambda: [holding("X", 2.0)], boom))
    assert symbols(conn) == {"X", "Y"}


def test_a_failed_login_is_tried_once_per_sync(conn):
    logins = []

    def login(settings):
        logins.append(1)
        raise ConnectorError("wrong password")
    s = spec(lambda: [], lambda: [], build_session=login)
    for op in s.registry.values():
        op.transport = "api"
    result = orchestrator.sync_one(conn, s)
    assert logins == [1] and result.error == "ConnectorError: wrong password"


def test_no_browser_login_after_a_failed_one(conn):
    browser = []

    def login(settings):
        raise AuthError("wrong password")
    s = spec(lambda: [], lambda: [], build_session=login)
    s.registry["op0"].transport = "api"
    s.browser_runner = lambda settings, op, params: browser.append(1)
    assert orchestrator.sync_one(conn, s).error == "AuthError: wrong password"
    assert browser == []


def test_no_login_after_the_browser_one_failed(conn):
    logins = []

    def runner(settings, op, params):
        logins.append("browser")
        raise AuthError("wrong password")
    s = spec(lambda: [], lambda: [], lambda: [], build_session=lambda s: logins.append("session"))
    s.registry["op2"].transport = "api"
    s.browser_runner = runner
    assert orchestrator.sync_one(conn, s).error == "AuthError: wrong password"
    assert logins == ["browser"]


# --- HTTP errors --------------------------------------------------------------
@pytest.mark.parametrize("status,error", [(401, "AuthError"), (500, "ConnectorError")])
def test_an_http_error_is_not_an_ok_sync(conn, status, error):
    class FakeSession:
        settings = None

        def request(self, method, path, **kw):
            return Response(status, {}, '{"error": "token expired"}', path)

        def close(self):
            pass
    op = Operation(name="get_accounts", description="", build=lambda p, s: RequestSpec("GET", "/x"),
                   parse=lambda resp: resp.json().get("accounts", []))     # like the scaffold's
    s = ConnectorSpec(name="s", load_settings=lambda: None, registry={op.name: op},
                      build_session=lambda settings: FakeSession())
    result = orchestrator.sync_one(conn, s)
    assert result.status == "error" and result.error == f"{error}: get_accounts -> HTTP {status}"


# --- Mercado Pago CSV -------------------------------------------------------
def test_report_with_other_columns_is_an_error():
    with pytest.raises(ConnectorError, match="DATE or BALANCE_AMOUNT"):
        parse_release_report("a")(Response(200, {}, "DATE,BALANCE_AMOUNT\n2026-01-01,5\n", "x"))
    with pytest.raises(ConnectorError, match="no BALANCE_AMOUNT column"):
        parse_release_report("a")(Response(200, {}, "DATE;OTHER\n2026-01-01;5\n", "x"))
