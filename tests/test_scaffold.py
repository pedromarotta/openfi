"""Scaffold generator: produces a valid, importable, self-registering plugin."""

import importlib
import sys

import pytest

from core.registry import CONNECTORS
from sneak.scaffold import create_connector, slugify


def test_slugify():
    assert slugify("Acme Bank") == "acme_bank"
    assert slugify("mp-2") == "mp_2"
    assert slugify("123") == "c_123"
    with pytest.raises(ValueError):
        slugify("  ")


def test_create_connector_writes_expected_files(tmp_path):
    root = create_connector("acme", tmp_path)
    assert root.name == "sneak_acme"
    pkg = root / "sneak_acme"
    for f in ("__init__.py", "config.py", "operations.py"):
        assert (pkg / f).exists()
    assert (root / "pyproject.toml").exists()
    text = (root / "pyproject.toml").read_text()
    assert 'sneak.connectors' in text and 'acme = "sneak_acme"' in text


def test_create_connector_refuses_overwrite(tmp_path):
    create_connector("acme", tmp_path)
    with pytest.raises(FileExistsError):
        create_connector("acme", tmp_path)


def test_generated_connector_imports_and_registers(tmp_path, monkeypatch):
    root = create_connector("demoxyz", tmp_path)
    monkeypatch.syspath_prepend(str(root))
    # its credential gate: registers only when the env var is set
    monkeypatch.setenv("DEMOXYZ_API_KEY", "k")
    sys.modules.pop("sneak_demoxyz", None)
    importlib.import_module("sneak_demoxyz")
    try:
        assert "demoxyz" in CONNECTORS
        # the registered spec exposes a runnable-looking operation
        spec = CONNECTORS["demoxyz"]
        assert "get_accounts" in spec.registry
    finally:
        CONNECTORS.pop("demoxyz", None)
        sys.modules.pop("sneak_demoxyz", None)
        # drop submodules so a re-run re-imports cleanly
        for m in list(sys.modules):
            if m.startswith("sneak_demoxyz"):
                sys.modules.pop(m, None)
