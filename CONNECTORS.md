# Writing a open-finance-arg connector

A connector teaches open-finance-arg how to read one provider (a bank, wallet, broker, card,
exchange…). It's small: a few **pure functions** that describe an HTTP request and
map the response onto normalized models, wired together by one `ConnectorSpec`.
Connectors are read-only — the write-guard blocks anything that looks mutating.

You can ship a connector two ways:

- **Bundled** — a package under `connectors/` in this repo (how galicia / mercadopago
  / ibkr / belo ship).
- **Plugin** — a standalone pip-installable package that advertises itself via the
  `open_finance_arg.connectors` entry point. This is the recommended path for third parties:
  no fork, no PR. `open-finance-arg new-connector` scaffolds one.

Everything you need is re-exported from the top-level `open-finance-arg` package — import from
there, never from the internal `core.*` modules.

```python
from open_finance_arg import (
    ConnectorSpec, Operation, RequestSpec, BaseSettings,
    Account, Transaction, Holding, Response, register, make_session,
)
```

## Quick start

```bash
open-finance-arg new-connector acme         # writes ./open_finance_arg_acme/
pip install -e ./open_finance_arg_acme      # installs it + its entry point
export ACME_API_KEY=...          # the credential your load_settings() reads
open-finance-arg list                       # 'acme' appears
open-finance-arg sync acme                  # run it
```

Then fill in the two pure functions per operation in
`open_finance_arg_acme/open_finance_arg_acme/operations.py`.

## The three pieces

### 1. Settings — `config.py`

Subclass `BaseSettings` (a frozen dataclass carrying the shared transport knobs:
`backend`, `impersonate`, `base_url`, `read_only`, `proxy`) and add your own fields.
Read them from the environment, prefixed by your connector name.

```python
from dataclasses import dataclass
import os
from open_finance_arg import BaseSettings

@dataclass(frozen=True)
class AcmeSettings(BaseSettings):
    api_key: str = ""

def load_settings() -> AcmeSettings:
    return AcmeSettings(
        backend=os.getenv("ACME_BACKEND", "httpx") or "httpx",
        base_url=os.getenv("ACME_BASE_URL", "https://api.acme.com").rstrip("/"),
        read_only=True,
        api_key=os.getenv("ACME_API_KEY", ""),
    )
```

Pick `backend="httpx"` for well-behaved REST APIs, or `"curl_cffi"` when a provider
fingerprints TLS/JA3 (anti-bot). `settings.require("api_key", ...)` raises a clear
error if a needed field is empty.

### 2. Operations — `operations.py`

An `Operation` is two **pure** functions (no I/O — so they unit-test against a saved
response fixture):

```python
build(params: dict, settings) -> RequestSpec     # describe the HTTP call
parse(response: Response)     -> models          # map payload -> normalized models
```

```python
from open_finance_arg import Account, Operation, RequestSpec, Response

def build_accounts(params, settings) -> RequestSpec:
    return RequestSpec(
        method="GET",
        path="/v1/accounts",                                   # joined onto base_url
        headers={"Authorization": f"Bearer {settings.api_key}"},
    )

def parse_accounts(resp: Response) -> list[Account]:
    return [
        Account(id=str(a["id"]), kind=a["type"], currency=a["currency"],
                number=str(a["number"]), balance=float(a["balance"]),
                account_type="fiat")
        for a in resp.json()["accounts"]
    ]

REGISTRY = {
    "get_accounts": Operation(
        name="get_accounts", description="List balances.",
        build=build_accounts, parse=parse_accounts,
    ),
}
```

`parse` may return a single model, a list, or a `MovementsPage`; the orchestrator
flattens whatever you return and routes it by type (see **Models** below).

The runtime does `build -> HTTP (through the guard) -> parse` for you. For flows
that aren't a single request (create-report → poll → download; two-step token
exchange), set `Operation(driver=...)` — a callable `(session, settings, params)
-> raw_text` — and `parse` runs on the result. For steps that can't be replayed
without a real browser (client-side-encrypted logins, SSO), set
`transport="browser"` and provide a `browser_runner` on the spec.

### 3. Registration — `__init__.py`

Build a `ConnectorSpec` and `register()` it — but only when the connector is
actually configured, so an unconfigured connector never errors during a sync.

```python
from open_finance_arg import ConnectorSpec, make_session, register
from .config import AcmeSettings, load_settings
from .operations import REGISTRY

def _build_session(settings: AcmeSettings):
    settings.require("api_key")
    return make_session(settings)

def setup() -> None:
    if load_settings().api_key:                 # gate on your credential
        register(ConnectorSpec(
            name="acme",
            load_settings=load_settings,
            build_session=_build_session,
            registry=REGISTRY,
            cadence="daily",                     # "15min" | "hourly" | "daily" | "manual"
        ))

setup()                                          # register on import
```

## Models

Emit these (all importable from `open-finance-arg`); the orchestrator normalizes and persists
them idempotently:

| model | for | keyed on |
|---|---|---|
| `Account` | a balance-bearing account/wallet | `(source, id)` — snapshot upsert |
| `Transaction` | one movement | `(source, external_id)` — insert-or-ignore |
| `Holding` | a position (crypto/equity/bond/fund) | `(source, account_id, symbol)` — snapshot |

`source` is stamped from the connector name if you leave it blank. For
`Transaction`, set `external_id` to a stable per-source id (or a `voucher`); if you
can't, the orchestrator hashes the salient fields so re-syncs don't duplicate.
Returning any `Holding`s replaces that source's full holdings snapshot (so sold-out
positions disappear) — so only return holdings from an op that yields the complete
current set.

## Discovery (how plugins are found)

`open-finance-arg` loads connectors from two places at startup:

1. the bundled `connectors` package, and
2. every installed package advertising the `open_finance_arg.connectors` entry point:

```toml
# in your plugin's pyproject.toml
[project.entry-points."open_finance_arg.connectors"]
acme = "open_finance_arg_acme"          # a module imported for its register() side effect
# or point at a callable:  acme = "open_finance_arg_acme:setup"
```

After `pip install`, `open-finance-arg list` shows your connector and the REST API serves its
data — with no changes to this repo. A plugin that fails to import is logged and
skipped, never taking down the service.

## Testing

Because `build` and `parse` are pure, test them offline against a saved (redacted)
response — no network, no credentials:

```python
from open_finance_arg import Response
from open_finance_arg_acme.operations import parse_accounts

def test_parse_accounts():
    resp = Response(200, {}, '{"accounts":[{"id":1,"type":"checking",'
                             '"currency":"USD","number":"9","balance":10.5}]}', "test://")
    accts = parse_accounts(resp)
    assert accts[0].balance == 10.5 and accts[0].currency == "USD"
```

See the bundled connectors and `tests/` for fuller examples (multi-step drivers,
browser transport, es-AR amount parsing).
