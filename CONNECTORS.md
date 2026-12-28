# Writing a openfi connector

A connector teaches openfi how to read one provider (a bank, wallet, broker, card,
exchange…). It's small: a few **pure functions** that describe an HTTP request and
map the response onto normalized models, wired together by one `ConnectorSpec`.
Connectors are read-only — the write-guard refuses anything that isn't a plain read,
except logins, known report requests and what you mark as a read (see `read_post` below).

You can ship a connector two ways:

- **Bundled** — a package under `connectors/` in this repo (how galicia / mercadopago
  / ibkr / belo ship).
- **Plugin** — a standalone pip-installable package that advertises itself via the
  `openfi.connectors` entry point. This is the recommended path for third parties:
  no fork, no PR. `openfi new-connector` scaffolds one.

Everything you need is re-exported from the top-level `openfi` package — import from
there, never from the internal `core.*` modules.

```python
from openfi import (
    ConnectorSpec, Operation, RequestSpec, BaseSettings,
    Account, Transaction, Holding, HoldingsSnapshot, Response, register, make_session,
)
```

## Quick start

```bash
openfi new-connector acme         # writes ./openfi_acme/
pip install -e ./openfi_acme      # installs it + its entry point
export ACME_API_KEY=...          # the credential your load_settings() reads
openfi list                       # 'acme' appears
openfi sync acme                  # run it
```

Then fill in the two pure functions per operation in
`openfi_acme/openfi_acme/operations.py`.

## The three pieces

### 1. Settings — `config.py`

Subclass `BaseSettings` (a frozen dataclass carrying the shared transport knobs:
`backend`, `impersonate`, `base_url`, `read_only`, `proxy`) and add your own fields.
Read them from the environment, prefixed by your connector name.

```python
from dataclasses import dataclass
import os
from openfi import BaseSettings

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
from openfi import Account, Operation, RequestSpec, Response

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

Some providers use POST to fetch data. The guard refuses those until you say the POST
only reads, with `read_post=True`:

```python
Operation(name="get_balances", description="List balances.",
          build=build_balances, parse=parse_balances,    # POST /v1/balances/query
          read_post=True)
```

It doesn't open everything: a path that looks like a transfer, payment or order is
refused anyway.

`parse` may return a single model, a list, or a `MovementsPage`; the orchestrator
flattens whatever you return and routes it by type (see **Models** below).

The runtime does `build -> HTTP (through the guard) -> parse` for you. A response with
status 400 or above is an error before it gets to `parse`. A `driver` has to check the
status of its own requests, and `parse` should raise if a 200 isn't what it expects:
returning nothing counts as a good sync and leaves the old balance there. For flows
that aren't a single request (create-report → poll → download; two-step token
exchange), set `Operation(driver=...)` — a callable `(session, settings, params)
-> raw_text` — and `parse` runs on the result. `read_post` doesn't reach a driver's
requests: it marks each POST that only reads itself, with
`session.request("POST", ..., read_post_ok=True)`. For steps that can't be replayed
without a real browser (client-side-encrypted logins, SSO), set
`transport="browser"` and provide a `browser_runner` on the spec. If it logs in and the
login fails, raise `openfi.AuthError`: nothing else in that sync will try to log in again.

### 3. Registration — `__init__.py`

Build a `ConnectorSpec` and `register()` it — but only when the connector is
actually configured, so an unconfigured connector never errors during a sync.

```python
from openfi import ConnectorSpec, make_session, register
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

Emit these (all importable from `openfi`); the orchestrator normalizes and persists
them idempotently:

| model | for | keyed on |
|---|---|---|
| `Account` | a balance-bearing account/wallet | `(source, id)` — snapshot upsert |
| `Transaction` | one movement | `(source, external_id)` — insert-or-ignore |
| `Holding` | a position (crypto/equity/bond/fund) | `(source, account_id, symbol)` — snapshot |

`source` is stamped from the connector name if you leave it blank. For
`Transaction`, set `external_id` to a stable per-source id (or a `voucher`); if you
can't, the orchestrator hashes the salient fields (and `account_id`, if you set it) so
re-syncs don't duplicate; identical rows in one result are kept as separate movements.
Returning any `Holding`s replaces that source's full holdings snapshot (so sold-out
positions disappear) — so only return holdings from an op that yields the complete
current set. An empty list changes nothing, because it could mean "didn't ask". If the
provider really said there are no positions, return `HoldingsSnapshot([])` and the
stored ones are removed.

If one operation fails, what the others returned is still saved and the sync is
recorded as an error.

## Discovery (how plugins are found)

`openfi` loads connectors from two places at startup:

1. the bundled `connectors` package, and
2. every installed package advertising the `openfi.connectors` entry point:

```toml
# in your plugin's pyproject.toml
[project.entry-points."openfi.connectors"]
acme = "openfi_acme"          # a module imported for its register() side effect
# or point at a callable:  acme = "openfi_acme:setup"
```

After `pip install`, `openfi list` shows your connector and the REST API serves its
data — with no changes to this repo. A plugin that fails to import is logged and
skipped, never taking down the service.

## Testing

Because `build` and `parse` are pure, test them offline against a saved (redacted)
response — no network, no credentials:

```python
from openfi import Response
from openfi_acme.operations import parse_accounts

def test_parse_accounts():
    resp = Response(200, {}, '{"accounts":[{"id":1,"type":"checking",'
                             '"currency":"USD","number":"9","balance":10.5}]}', "test://")
    accts = parse_accounts(resp)
    assert accts[0].balance == 10.5 and accts[0].currency == "USD"
```

See the bundled connectors and `tests/` for fuller examples (multi-step drivers,
browser transport, es-AR amount parsing).
