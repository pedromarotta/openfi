"""The read-only guard, called the way the runtime calls it. Offline."""

import pytest

from openfi.connectors.galicia import operations as gops
from openfi.connectors.galicia.config import Settings
from openfi.connectors.ibkr import operations as ibkr
from openfi.connectors.ibkr.config import IBKRSettings
from openfi.connectors.mercadopago import reports
from openfi.connectors.mercadopago.config import MPSettings
from openfi.core import guard
from openfi.core.config import BaseSettings
from openfi.core.errors import WriteGuardError
from openfi.core.operations import Operation, RequestSpec, run
from openfi.core.session import Response, Session


class FakeBackend:
    """Stands in for httpx / curl_cffi: records requests, answers from a list."""

    def __init__(self, *texts):
        self.calls, self.texts = [], list(texts)

    def request(self, method, url, **kw):
        self.calls.append((method, url))
        return Response(200, {}, self.texts.pop(0) if self.texts else "{}", url)


@pytest.fixture
def fake_session(monkeypatch):
    def make(settings, *texts):
        backend = FakeBackend(*texts)
        monkeypatch.setattr(Session, "_build_impl", lambda self: backend)
        return Session(settings), backend
    return make


@pytest.mark.parametrize("method,path", [
    ("POST", "/v1/orders"),
    ("POST", "/v1/withdrawals"),
    ("POST", "/v1/orders?auth=1"),
    ("DELETE", "/v1/sessions"),
    ("PUT", "/v1/authorized-limits"),
    ("POST", "/oauth/withdraw"),
    ("POST", "/authorize-trade"),
    ("DELETE", "/token/x"),
    ("DELETE", "/oauth/token"),
    ("POST", "/AccountManagement/FlexWebService/SendRequest"),
])
@pytest.mark.parametrize("read_post_ok", [False, True])
def test_refused(method, path, read_post_ok):
    with pytest.raises(WriteGuardError):
        guard.check(method, path, read_only=True, read_post_ok=read_post_ok)


@pytest.mark.parametrize("path", ["/v1/limits?next=/token", "/v1/limits#/token"])
def test_a_login_word_after_the_path_does_not_count(path):
    with pytest.raises(WriteGuardError):
        guard.check("POST", path, read_only=True)


@pytest.mark.parametrize("path", ["/Users/LogIn", "/oauth/token", "/oauth/token/", "/login?x=1"])
def test_login_posts_pass(path):
    guard.check("POST", path, read_only=True)


def test_listing_orders_is_still_a_read():
    guard.check("GET", "/v1/orders", read_only=True)


def test_error_tells_connector_authors_what_to_do():
    with pytest.raises(WriteGuardError, match="read_post=True.*read_post_ok=True"):
        guard.check("POST", "/v1/balances/query", read_only=True)


def _post_op(path, **kw):
    return Operation(name="x", description="", build=lambda p, s: RequestSpec("POST", path),
                     parse=lambda r: r.text, **kw)


@pytest.mark.parametrize("kw", [{}, {"read_post": True}])
def test_order_never_reaches_the_network(fake_session, kw):
    session, backend = fake_session(BaseSettings(base_url="https://api.test"))
    with pytest.raises(WriteGuardError):
        run(session, _post_op("/v1/orders", **kw))
    assert backend.calls == []


def test_a_post_that_reads_must_say_so(fake_session):
    session, backend = fake_session(BaseSettings(base_url="https://api.test"))
    with pytest.raises(WriteGuardError):
        run(session, _post_op("/v1/balances/query"))
    assert backend.calls == []
    run(session, _post_op("/v1/balances/query", read_post=True))
    assert backend.calls == [("POST", "https://api.test/v1/balances/query")]


# --- every request the bundled connectors make goes through -----------------
def test_galicia_requests_pass(fake_session):
    settings = Settings(dni="1", usuario="u", clave="c", backend="httpx", impersonate="",
                        base_url="https://bank.test", cuentas_url="https://cuentas.test",
                        read_only=True, proxy=None)
    data = '{"Model": {"Html": "", "Movimientos": []}}'
    session, backend = fake_session(settings, data, data)
    run(session, gops.SECCION_MIS_CUENTAS)
    run(session, gops.MOVIMIENTOS_CUENTA, {"fd": "01/01/2026", "fh": "02/01/2026"})
    run(session, gops.LOGIN, {"verification_token": "t", "encripted_password": "e"})
    assert [u for _, u in backend.calls] == [
        "https://bank.test/Dashboard/GetSeccionMisCuentas",
        "https://cuentas.test/Cuentas/GetMovimientosCuenta",
        "https://bank.test/Users/LogIn",
    ]


def test_mercadopago_requests_pass(fake_session, monkeypatch):
    monkeypatch.setattr(reports.time, "sleep", lambda s: None)
    session, backend = fake_session(
        MPSettings(base_url="https://mp.test", access_token="t"),
        "[]", "{}", '[{"file_name": "release-1.csv"}]', "DATE;BALANCE_AMOUNT\n")
    reports.release_report_driver(session, session.settings, None)
    assert backend.calls == [
        ("GET", "https://mp.test/v1/account/release_report/list"),
        ("POST", "https://mp.test/v1/account/release_report"),
        ("GET", "https://mp.test/v1/account/release_report/list"),
        ("GET", "https://mp.test/v1/account/release_report/release-1.csv"),
    ]


def test_ibkr_requests_pass(fake_session, monkeypatch):
    monkeypatch.setattr(ibkr.time, "sleep", lambda s: None)
    base = "https://ib.test/AccountManagement/FlexWebService"
    session, backend = fake_session(
        IBKRSettings(base_url="https://ib.test", flex_token="t", query_id="q"),
        "<FlexStatementResponse><Status>Success</Status><ReferenceCode>1</ReferenceCode>"
        f"<Url>{base}/GetStatement</Url></FlexStatementResponse>",
        "<FlexQueryResponse/>")
    ibkr.flex_statement_driver(session, session.settings, None)
    assert backend.calls == [("GET", f"{base}/SendRequest"), ("GET", f"{base}/GetStatement")]
