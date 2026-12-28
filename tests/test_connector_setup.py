"""Importing, enabling and logging in connectors. No browser, no .env, no network."""

import importlib
import subprocess
import sys

import pytest

from openfi.connectors import galicia
from openfi.connectors.belo.fallback import playwright_belo
from openfi.connectors.galicia.fallback import playwright_login
from openfi.core.registry import CONNECTORS

CREDENTIALS = ("GALICIA_DNI", "GALICIA_USUARIO", "GALICIA_CLAVE")

IMPORT_ALL = """
import importlib, pkgutil, sys
import dotenv
dotenv.load_dotenv = lambda *a, **k: False
sys.modules["playwright"] = None            # importing it raises ImportError
import openfi.connectors as c
names = [m.name for m in pkgutil.walk_packages(c.__path__, c.__name__ + ".")]
for name in names:
    importlib.import_module(name)
assert "openfi.connectors.galicia.fallback.playwright_login" in names, names
"""


def test_every_connector_module_imports_without_playwright():
    r = subprocess.run([sys.executable, "-c", IMPORT_ALL], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


@pytest.fixture
def reload_galicia(monkeypatch):
    """Re-run the package's registration under the current environment."""
    saved = CONNECTORS.pop("galicia", None)
    yield lambda: importlib.reload(galicia)
    CONNECTORS.pop("galicia", None)
    if saved:
        CONNECTORS["galicia"] = saved


@pytest.mark.parametrize("given", [(), CREDENTIALS[:2]])
def test_galicia_is_off_without_all_three_credentials(monkeypatch, reload_galicia, given):
    for k in CREDENTIALS:
        monkeypatch.delenv(k, raising=False)
    for k in given:
        monkeypatch.setenv(k, "x")
    reload_galicia()
    assert "galicia" not in CONNECTORS


@pytest.mark.parametrize("base_url", [None, "", "  "])
def test_three_credentials_are_enough_for_galicia(monkeypatch, reload_galicia, base_url):
    for k in CREDENTIALS:
        monkeypatch.setenv(k, "x")
    monkeypatch.delenv("GALICIA_BASE_URL", raising=False)
    if base_url is not None:
        monkeypatch.setenv("GALICIA_BASE_URL", base_url)
    reload_galicia()
    assert CONNECTORS["galicia"].load_settings().base_url == \
        "https://onlinebanking.bancogalicia.com.ar"


def test_galicia_logs_in_with_a_browser_only_when_there_are_no_cookies(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for k in CREDENTIALS:
        monkeypatch.setenv(k, "x")
    logins = []
    monkeypatch.setattr(playwright_login, "session_from_browser_login",
                        lambda settings: logins.append(1) or "browser session")
    settings = galicia.load_settings()
    assert galicia._build_session(settings) == "browser session" and logins == [1]

    playwright_login.save_cookies([{"name": "a", "value": "b", "domain": "bank.test"}])
    with galicia._build_session(settings) as session:
        assert session != "browser session" and logins == [1]


@pytest.mark.parametrize("module,name", [
    (playwright_login, "galicia.storage.json"), (playwright_belo, "belo.storage.json")])
def test_cookie_file_is_private(tmp_path, monkeypatch, module, name):
    monkeypatch.chdir(tmp_path)
    module.save_cookies([{"name": "a"}])
    assert (tmp_path / name).stat().st_mode & 0o777 == 0o600
    (tmp_path / name).chmod(0o644)          # left readable by an older version
    module.save_cookies([{"name": "a"}])
    assert (tmp_path / name).stat().st_mode & 0o777 == 0o600
