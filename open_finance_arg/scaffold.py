"""Generate a new connector as a self-contained, installable plugin package.

    open-finance-arg new-connector acme            # -> ./open_finance_arg_acme/  (a pip-installable plugin)

The generated package imports only the stable `open-finance-arg` SDK, self-registers when
configured, and advertises itself under the `open_finance_arg.connectors` entry point so
that `pip install .` makes `open-finance-arg` discover it automatically. Fill in the two
pure functions in operations.py (build the request, parse the response) and it's
live. Nothing here touches the network.
"""

from __future__ import annotations

import re
from pathlib import Path

__all__ = ["create_connector", "slugify"]


def slugify(name: str) -> str:
    s = re.sub(r"[^0-9a-zA-Z]+", "_", name.strip().lower()).strip("_")
    if not s:
        raise ValueError("connector name must contain a letter or digit")
    if s[0].isdigit():
        s = "c_" + s
    return s


def _camel(slug: str) -> str:
    return "".join(part.capitalize() for part in slug.split("_"))


def _render(template: str, slug: str) -> str:
    return (template
            .replace("__NAME__", slug)
            .replace("__CLASS__", _camel(slug))
            .replace("__UPPER__", slug.upper()))


def create_connector(name: str, out_dir: str | Path = ".") -> Path:
    """Write a `open_finance_arg_<slug>/` plugin package under `out_dir`. Returns its path."""
    slug = slugify(name)
    pkg = f"open_finance_arg_{slug}"
    root = Path(out_dir) / pkg
    if root.exists():
        raise FileExistsError(f"{root} already exists")
    src = root / pkg
    src.mkdir(parents=True)

    (src / "__init__.py").write_text(_render(_INIT, slug))
    (src / "config.py").write_text(_render(_CONFIG, slug))
    (src / "operations.py").write_text(_render(_OPS, slug))
    (root / "pyproject.toml").write_text(_render(_PYPROJECT, slug))
    (root / "README.md").write_text(_render(_README, slug))
    return root


# ---------------------------------------------------------------------------
# Templates (placeholders: __NAME__ slug, __CLASS__ CamelCase, __UPPER__ ENV prefix)
# ---------------------------------------------------------------------------
_INIT = '''"""__NAME__ connector for open-finance-arg (generated scaffold).

Registers a ConnectorSpec when its credentials are configured. `setup()` runs on
import (so `import open_finance_arg___NAME__` is enough) and is also the entry-point target.
"""

from __future__ import annotations

from open_finance_arg import ConnectorSpec, make_session, register

from .config import __CLASS__Settings, load_settings
from .operations import REGISTRY


def _build_session(settings: __CLASS__Settings):
    settings.require("api_key")          # adjust to your auth requirement(s)
    return make_session(settings)


def setup() -> None:
    """Register this connector iff it's configured (gate on your credential)."""
    settings = load_settings()
    if settings.api_key:
        register(ConnectorSpec(
            name="__NAME__",
            load_settings=load_settings,
            build_session=_build_session,
            registry=REGISTRY,
            cadence="daily",             # "15min" | "hourly" | "daily" | "manual"
        ))


setup()
'''

_CONFIG = '''"""Settings for the __NAME__ connector (env-prefixed __UPPER___*)."""

from __future__ import annotations

import os
from dataclasses import dataclass

from open_finance_arg import BaseSettings


@dataclass(frozen=True)
class __CLASS__Settings(BaseSettings):
    # Add your connector's own credentials/knobs here.
    api_key: str = ""


def load_settings() -> __CLASS__Settings:
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except Exception:
        pass
    return __CLASS__Settings(
        backend=os.getenv("__UPPER___BACKEND", "httpx") or "httpx",
        base_url=os.getenv("__UPPER___BASE_URL", "https://api.example.com").rstrip("/"),
        read_only=True,
        api_key=os.getenv("__UPPER___API_KEY", ""),
    )
'''

_OPS = '''"""Build/parse pairs for the __NAME__ connector.

Each Operation is two PURE functions:
  build(params, settings) -> RequestSpec   # no I/O, just describe the HTTP call
  parse(response)         -> models        # no I/O, map payload -> normalized models
so they unit-test against a saved response fixture. The sync orchestrator's
run() does build -> HTTP -> parse; it collects Account / Transaction / Holding
results and persists them.
"""

from __future__ import annotations

from typing import Any

from open_finance_arg import Account, Operation, RequestSpec, Response, Transaction  # noqa: F401


def build_accounts(params: dict[str, Any], settings) -> RequestSpec:
    # TODO: point this at your provider's balances/accounts endpoint.
    return RequestSpec(
        method="GET",
        path="/v1/accounts",
        headers={"Authorization": f"Bearer {settings.api_key}"},
    )


def parse_accounts(resp: Response) -> list[Account]:
    data = resp.json()
    # TODO: map the provider payload onto normalized Account(s).
    return [
        Account(
            id=str(a["id"]),
            kind=a.get("type", ""),
            currency=a.get("currency", ""),
            number=str(a.get("number", a.get("id", ""))),
            balance=float(a.get("balance", 0) or 0),
            account_type="fiat",         # "fiat" | "crypto" | "wallet" | "brokerage"
        )
        for a in data.get("accounts", [])
    ]


REGISTRY = {
    "get_accounts": Operation(
        name="get_accounts",
        description="List account balances.",
        build=build_accounts,
        parse=parse_accounts,
    ),
    # Add more ops (transactions, holdings) the same way.
}
'''

_PYPROJECT = '''[project]
name = "open-finance-arg-__NAME__"
version = "0.1.0"
description = "open-finance-arg connector for __NAME__"
requires-python = ">=3.11"
dependencies = ["open-finance-arg"]

# This is what makes `open-finance-arg` discover the connector after `pip install .`
[project.entry-points."open_finance_arg.connectors"]
__NAME__ = "open_finance_arg___NAME__"

[build-system]
requires = ["setuptools>=68"]
build-backend = "setuptools.build_meta"

[tool.setuptools]
packages = ["open_finance_arg___NAME__"]
'''

_README = '''# open-finance-arg-__NAME__

A [open-finance-arg](https://github.com/pedromarotta/open-finance-arg) connector for **__NAME__**.

## Develop

1. Implement `build_*` / `parse_*` in `open_finance_arg___NAME__/operations.py` — two pure
   functions per operation (describe the request, map the response to
   `Account` / `Transaction` / `Holding`).
2. Declare any credentials in `open_finance_arg___NAME__/config.py` and gate registration
   on them in `__init__.py`.

## Install & enable

```bash
pip install -e .                 # installs the plugin + its entry point
export __UPPER___API_KEY=...     # the credential your load_settings() reads
open-finance-arg list                       # __NAME__ now appears
open-finance-arg sync __NAME__              # run it
```

`open-finance-arg` discovers this package automatically via the `open_finance_arg.connectors`
entry point — no edits to the core repo required.
'''
