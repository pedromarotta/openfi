"""A whole Galicia sync against a stub bank: a stub Playwright browser and a stub HTTP
backend that share the same "server". Nothing is sent anywhere."""

import json
import sys
from contextlib import nullcontext
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

from openfi.connectors import galicia
from openfi.connectors.galicia.fallback import playwright_login
from openfi.core.errors import AuthError
from openfi.core.session import Response, Session
from openfi.storage import db, repo
from openfi.sync import orchestrator

FIXTURES = Path(__file__).parent / "fixtures"
ACCOUNTS = (FIXTURES / "get_seccion_mis_cuentas.json").read_text(encoding="utf-8")
MOVEMENTS = (FIXTURES / "get_movimientos_cuenta.json").read_text(encoding="utf-8")
BANK = "https://bank.test"


def cookie(value):
    return {"name": "sid", "value": value, "domain": "bank.test", "path": "/"}


class Bank:
    """Accepts the password or not. `failed_login_url` is where a rejected login ends."""

    def __init__(self, accepts, failed_login_url="/login"):
        self.accepts, self.failed_login_url = accepts, failed_login_url
        self.submits = 0
        self.jar = []

    # --- playwright: browser, context and page in one -------------------------
    def __enter__(self):
        self.chromium = SimpleNamespace(launch=lambda headless: self)
        return self

    def __exit__(self, *exc):
        pass

    def new_context(self):
        self.jar = []
        return self

    def new_page(self):
        return self

    def add_cookies(self, cookies):
        self.jar = list(cookies)

    def cookies(self):
        return self.jar

    def close(self):
        pass

    def goto(self, url, **kw):
        logged_in = cookie("good") in self.jar
        self.url = url if logged_in else f"{BANK}/login"
        if not logged_in:
            self.jar = [cookie("anonymous")]

    def locator(self, sel):
        def noop(*args, **kw):
            pass
        field = SimpleNamespace(click=noop, press_sequentially=noop, press=noop)
        field.nth = lambda i: field
        return field

    def wait_for_selector(self, sel, **kw):
        pass

    def click(self, sel):
        assert sel == "#submitButton"
        self.submits += 1
        if self.accepts:
            self.jar = [cookie("good")]
        self.url = BANK + ("/inicio" if self.accepts else self.failed_login_url)

    def wait_for_url(self, matches, timeout):
        if not matches(self.url):
            raise TimeoutError("still there")

    def expect_response(self, matches, timeout):
        return nullcontext(SimpleNamespace(value=SimpleNamespace(text=lambda: MOVEMENTS)))


class Backend:
    """The HTTP client: a login page, with status 200, unless the cookie is good."""

    def __init__(self):
        self.cookies = self
        self.sid = None

    def set(self, name, value, **kw):
        self.sid = value

    def request(self, method, url, **kw):
        return Response(200, {}, ACCOUNTS if self.sid == "good" else "<html>login</html>", url)


@pytest.fixture
def bank(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for k in ("DNI", "USUARIO", "CLAVE"):
        monkeypatch.setenv(f"GALICIA_{k}", "x")
    monkeypatch.setenv("GALICIA_BASE_URL", BANK)
    monkeypatch.setattr(Session, "_build_impl", lambda self: Backend())

    def make(**kw):
        b = Bank(**kw)
        module = ModuleType("playwright.sync_api")
        module.sync_playwright = lambda: b
        monkeypatch.setitem(sys.modules, "playwright", ModuleType("playwright"))
        monkeypatch.setitem(sys.modules, "playwright.sync_api", module)
        return b
    return make


@pytest.fixture
def conn():
    c = db.connect(":memory:")
    yield c
    c.close()


@pytest.mark.parametrize("saved", [None, "expired"])
@pytest.mark.parametrize("failed_login_url", ["/login", "/Users/LogIn"])
def test_a_rejected_password_is_submitted_once(bank, conn, saved, failed_login_url):
    if saved:
        playwright_login.save_cookies([cookie(saved)])
    b = bank(accepts=False, failed_login_url=failed_login_url)
    result = orchestrator.sync_one(conn, galicia.SPEC)
    assert b.submits == 1
    assert result.status == "error" and result.error.startswith("AuthError: Galicia login failed")
    # the failed login's cookies are not kept
    assert playwright_login.load_cookies() == ([cookie(saved)] if saved else None)


def test_a_rejected_login_returns_no_cookies(bank):
    b = bank(accepts=False)
    with pytest.raises(AuthError):
        playwright_login.session_from_browser_login(galicia.load_settings())
    assert b.submits == 1 and not playwright_login.COOKIE_FILE.exists()


@pytest.mark.parametrize("saved,submits", [(None, 1), ("expired", 1), ("good", 0)])
def test_balances_are_read_with_the_cookies_of_this_sync(bank, conn, saved, submits):
    if saved:
        playwright_login.save_cookies([cookie(saved)])
    b = bank(accepts=True)
    result = orchestrator.sync_one(conn, galicia.SPEC)
    assert (result.status, result.error, b.submits) == ("ok", None, submits)
    assert len(repo.list_accounts(conn)) == 2 and result.n_inserted == 2
    assert json.loads(playwright_login.COOKIE_FILE.read_text()) == [cookie("good")]
