"""REST API tests via FastAPI TestClient against a seeded temp DB. Offline."""

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from open_finance_arg.core.models import Account, Holding, Transaction  # noqa: E402
from open_finance_arg.api import create_app  # noqa: E402
from open_finance_arg.settings import ServiceSettings  # noqa: E402
from open_finance_arg.storage import db, repo  # noqa: E402

KEY = "test-key-123"


def _seed(path):
    conn = db.connect(str(path))
    repo.upsert_accounts(conn, [
        Account(id="1", kind="wallet", currency="ARS", number="1", source="mp_a",
                account_type="wallet", balance=1000.0),
        Account(id="U1", kind="brokerage", currency="USD", number="U1", source="ibkr",
                account_type="brokerage", balance=50.0),
    ])
    repo.upsert_transactions(conn, [
        Transaction(date="2026-06-01", description="a", amount=-10.0, currency="ARS",
                    source="mp_a", external_id="a", account_id="1"),
        Transaction(date="2026-06-05", description="b", amount=20.0, currency="USD",
                    source="mp_a", external_id="b", account_id="1"),
    ])
    repo.upsert_holdings(conn, [
        Holding(source="ibkr", account_id="U1", symbol="AAPL", quantity=3,
                currency="USD", market_value=600.0),
    ])
    repo.record_sync(conn, "mp_a", "2026-06-05T00:00:00+00:00",
                     "2026-06-05T00:00:05+00:00", "ok", {"transactions": 2})
    conn.close()


@pytest.fixture
def client(tmp_path):
    path = tmp_path / "test.db"
    _seed(path)
    app = create_app(ServiceSettings(db_path=str(path), api_keys=(KEY,)))
    return TestClient(app)


@pytest.fixture
def open_client(tmp_path):
    path = tmp_path / "open.db"
    _seed(path)
    app = create_app(ServiceSettings(db_path=str(path)))  # no keys -> open mode
    return TestClient(app)


def h(key=KEY):
    return {"X-API-Key": key}


def test_health_is_public(client):
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok" and body["auth"] == "enabled"
    assert body["connectors"] >= 1  # galicia always registers


def test_auth_required(client):
    assert client.get("/accounts").status_code == 401
    assert client.get("/accounts", headers=h("wrong")).status_code == 401
    assert client.get("/accounts", headers=h()).status_code == 200


def test_accounts_and_filter(client):
    r = client.get("/accounts", headers=h())
    assert {a["source"] for a in r.json()} == {"mp_a", "ibkr"}
    r = client.get("/accounts", headers=h(), params={"source": "ibkr"})
    assert [a["id"] for a in r.json()] == ["U1"]
    # internal fields are not leaked
    assert "raw" not in r.json()[0] and "select_index" not in r.json()[0]


def test_transactions_pagination_and_filter(client):
    r = client.get("/transactions", headers=h())
    body = r.json()
    assert body["total"] == 2 and len(body["items"]) == 2
    assert body["items"][0]["external_id"] == "b"  # newest date first
    r = client.get("/transactions", headers=h(), params={"currency": "ARS"})
    assert r.json()["total"] == 1
    r = client.get("/transactions", headers=h(), params={"limit": 1, "offset": 1})
    assert [t["external_id"] for t in r.json()["items"]] == ["a"]


def test_holdings_and_summary(client):
    assert client.get("/holdings", headers=h()).json()[0]["symbol"] == "AAPL"
    s = client.get("/summary", headers=h()).json()
    assert s["cash_by_currency"] == {"ARS": 1000.0, "USD": 50.0}
    assert s["holdings_value_by_currency"] == {"USD": 600.0}


def test_connectors_and_syncs(client):
    names = {c["name"] for c in client.get("/connectors", headers=h()).json()}
    assert "galicia" in names
    runs = client.get("/syncs", headers=h(), params={"source": "mp_a"}).json()
    assert runs[0]["status"] == "ok"


def test_sync_unknown_connector_is_noop(client):
    # filtering to a non-registered name yields no runs -> deterministic, no network
    r = client.post("/sync", headers=h(), params={"connector": "_nonexistent"})
    assert r.status_code == 200 and r.json() == []


def test_open_mode_needs_no_key(open_client):
    r = open_client.get("/accounts")
    assert r.status_code == 200
    assert open_client.get("/health").json()["auth"] == "open"
