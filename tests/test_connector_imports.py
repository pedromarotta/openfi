"""Import smoke test for every connector package — including its `fallback/`
submodules and any `tools/*` scripts that import from the openfi package.

Why this exists: the "DB in CWD" packaging refactor deleted `REPO_ROOT` from
`openfi.core.config`, but the galicia + belo `fallback/*.py` still imported it.
The pure-parser tests never touch those import paths, so both connectors silently
raised ImportError on load in production (galicia went to `never` synced) with a
green test suite. This walks every connector subpackage and imports it, so a
future rename fails HERE instead of at sync time.

These modules keep heavy optional deps (playwright, etc.) behind lazy in-function
imports, so importing the module itself must succeed with only the base deps.
"""

from __future__ import annotations

import importlib
import pkgutil

import pytest

import openfi.connectors as connectors_pkg


def _all_submodules(pkg) -> list[str]:
    names = []
    for info in pkgutil.walk_packages(pkg.__path__, pkg.__name__ + "."):
        names.append(info.name)
    return names


CONNECTOR_MODULES = _all_submodules(connectors_pkg)


def test_there_are_connectors_to_import():
    # Guard against the walk silently finding nothing (e.g. path bug).
    assert any(m.count(".") >= 3 for m in CONNECTOR_MODULES), CONNECTOR_MODULES


@pytest.mark.parametrize("modname", CONNECTOR_MODULES)
def test_connector_submodule_imports(modname):
    """Every connector module + fallback submodule must import cleanly.

    Catches dangling `from openfi.core.config import <gone-symbol>` and similar
    rot introduced by refactors/renames.
    """
    importlib.import_module(modname)
