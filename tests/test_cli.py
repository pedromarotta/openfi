"""CLI behaviour, run in an empty temp folder. No network, no real .env."""

import os
import sys

import pytest

from openfi import cli, service
from openfi.core.models import Account
from openfi.core.operations import Operation
from openfi.core.registry import CONNECTORS, ConnectorSpec
from openfi.storage import db


@pytest.fixture(autouse=True)
def clean(tmp_path, monkeypatch):
    """Empty folder, no OPENFI_* variables, no connectors; all restored afterwards."""
    monkeypatch.chdir(tmp_path)
    for k in [k for k in os.environ if k.startswith("OPENFI_")]:
        monkeypatch.delenv(k)
    service.ensure_connectors_loaded()
    saved, env = dict(CONNECTORS), dict(os.environ)
    CONNECTORS.clear()
    yield
    CONNECTORS.clear()
    CONNECTORS.update(saved)
    for k in set(os.environ) - set(env):     # what a test's .env added
        del os.environ[k]


def register_fake(runner=lambda settings, op, params: ""):
    op = Operation(name="get", description="", build=None, transport="browser",
                   parse=lambda r: Account(id="1", kind="k", currency="ARS", number="1"))
    CONNECTORS["fake"] = ConnectorSpec(
        name="fake", load_settings=lambda: None, build_session=lambda s: None,
        registry={"get": op}, browser_runner=runner)


@pytest.fixture
def served(monkeypatch):
    """What uvicorn.run was called with, instead of serving."""
    uvicorn = pytest.importorskip("uvicorn")
    pytest.importorskip("fastapi")
    calls = []
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: calls.append((app, kw)))
    return calls


@pytest.mark.parametrize("cmd,code", [("list", 0), ("status", 0), ("sync", 1)])
def test_nothing_configured_says_what_to_do(tmp_path, capsys, cmd, code):
    assert cli.main([cmd]) == code
    out = capsys.readouterr().out
    assert out == ("No connectors configured. Copy .env.example to .env and fill in an "
                   "account, or run `openfi demo` to look around.\n")
    assert list(tmp_path.iterdir()) == []


def test_sync_unknown_name_syncs_nothing(capsys):
    assert cli.main(["sync", "nosuch"]) == 2
    assert "Unknown connector: nosuch. Available: none" in capsys.readouterr().err

    synced = []
    register_fake(lambda *a: synced.append(1) or "")
    assert cli.main(["sync", "fake", "nosuch"]) == 2
    assert "Unknown connector: nosuch. Available: fake" in capsys.readouterr().err
    assert synced == []


def test_sync_without_playwright_prints_the_install_commands(capsys):
    def runner(*a):
        raise ModuleNotFoundError("No module named 'playwright'")
    register_fake(runner)
    assert cli.main(["sync"]) == 2
    err = capsys.readouterr().err
    assert 'pip install -e ".[fallback]"' in err and "playwright install chromium" in err


# --- one database, one .env ------------------------------------------------
@pytest.mark.parametrize("cmd", ["list", "sync", "status"])
def test_commands_use_openfi_db_path(tmp_path, monkeypatch, cmd):
    (tmp_path / "elsewhere").mkdir()
    path = tmp_path / "elsewhere" / "c.db"
    monkeypatch.setenv("OPENFI_DB_PATH", str(path))
    register_fake()
    cli.main([cmd])
    assert path.exists() and not (tmp_path / "finance.db").exists()


def test_env_file_in_this_folder_is_read_but_does_not_override(tmp_path, monkeypatch):
    (tmp_path / ".env").write_text("OPENFI_DB_PATH=from_env_file.db\nOPENFI_API_PORT=4139\n")
    monkeypatch.setenv("OPENFI_API_PORT", "4138")
    register_fake()
    cli.main(["list"])
    assert (tmp_path / "from_env_file.db").exists()
    assert os.environ["OPENFI_API_PORT"] == "4138"


def test_new_database_is_private_and_an_existing_mode_is_kept(tmp_path):
    path = tmp_path / "x.db"
    db.connect(path).close()
    assert path.stat().st_mode & 0o777 == 0o600
    path.chmod(0o640)
    db.connect(path).close()
    assert path.stat().st_mode & 0o777 == 0o640


# --- serve -----------------------------------------------------------------
def test_serve_needs_a_key_beyond_this_machine(monkeypatch, capsys, served):
    assert cli.main(["serve", "--host", "0.0.0.0"]) == 1
    assert "OPENFI_API_KEYS" in capsys.readouterr().err and served == []

    assert cli.main(["serve"]) == 0
    monkeypatch.setenv("OPENFI_API_KEYS", "k")
    assert cli.main(["serve", "--host", "0.0.0.0"]) == 0
    assert [kw["host"] for _, kw in served] == ["127.0.0.1", "0.0.0.0"]


@pytest.mark.parametrize("missing", ["uvicorn", "fastapi"])
def test_without_the_api_extra(monkeypatch, capsys, served, missing):
    monkeypatch.setitem(sys.modules, missing, None)      # importing it raises ImportError
    assert cli.main(["serve"]) == 1
    assert 'pip install -e ".[api]"' in capsys.readouterr().err
    assert cli.main(["demo"]) == 0
    out = capsys.readouterr().out
    assert "FAKE1" in out and out.endswith('pip install -e ".[api]"\n')
    assert served == []


# --- demo ------------------------------------------------------------------
def test_demo_never_touches_your_data(tmp_path, monkeypatch, served):
    from fastapi.testclient import TestClient

    monkeypatch.setenv("OPENFI_DB_PATH", str(tmp_path / "mine.db"))
    monkeypatch.setenv("OPENFI_API_KEYS", "k")
    register_fake()
    assert cli.main(["demo", "--port", "4130"]) == 0

    assert {p.name.removesuffix("-wal").removesuffix("-shm")
            for p in tmp_path.iterdir()} == {"demo.db"}
    assert CONNECTORS == {}
    app, kw = served[0]
    assert kw == {"host": "127.0.0.1", "port": 4130}
    client = TestClient(app, base_url="http://127.0.0.1:4130")
    assert client.get("/summary").json()["counts"] == {
        "accounts": 4, "transactions": 15, "holdings": 3}
    assert client.post("/sync").json() == []


def test_demo_data_loads_once():
    from openfi import demo, storage

    conn = db.connect(":memory:")
    demo.load(conn)
    before = storage.portfolio_summary(conn)
    demo.load(conn)
    assert storage.portfolio_summary(conn) == before
    assert before["counts"]["transactions"] == 15
