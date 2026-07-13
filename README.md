# Open Finance Arg

[![CI](https://github.com/pedromarotta/open-finance-arg/actions/workflows/ci.yml/badge.svg)](https://github.com/pedromarotta/open-finance-arg/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python](https://img.shields.io/badge/python-3.11%2B-blue.svg)
[![PRs welcome](https://img.shields.io/badge/PRs-welcome-brightgreen.svg)](CONTRIBUTING.md)

Local, **read-only** personal-finance aggregator and **service**. It pulls
balances, transactions, and holdings from banks / wallets / brokers through
pluggable connectors into one local SQLite file (`finance.db`), and serves them
to your apps over a small REST API. Credentials live in a gitignored `.env`; data
stays on your machine — it talks only to each provider's own API and your local disk.

Three ways to use it:

- **CLI** — `open-finance-arg sync` / `open-finance-arg list` / `open-finance-arg status` for a personal tracker.
- **Service** — `open-finance-arg serve` exposes a read API (accounts, transactions,
  holdings, summary) with API-key auth and OpenAPI docs, so your own apps consume
  a normalized, connector-agnostic view.
- **Plugin SDK** — anyone can add a connector as a pip-installable package
  (discovered via entry points); `open-finance-arg new-connector` scaffolds one. See
  [CONNECTORS.md](CONNECTORS.md).

> Read-only by design: a write-guard (`core/guard.py`) refuses anything that
> looks state-mutating (transfers, payments) — even if you flip `*_READ_ONLY=false`.
> Single-tenant / self-hosted: you run your own instance against your own accounts.

## What it does

```bash
open-finance-arg list             # connectors, cadence, last successful sync, staleness limit
open-finance-arg sync             # sync all enabled connectors into finance.db
open-finance-arg sync ibkr mp_a   # sync only the named connectors
open-finance-arg status           # which connectors are stale (no recent OK sync)
open-finance-arg serve            # run the REST API (apps consume this)
open-finance-arg new-connector x  # scaffold a new connector plugin package
```

(`python cli.py ...` still works as a shim.) `sync` runs each connector in
isolation (one failure never aborts the others), records every run in
`sync_runs`, and upserts results idempotently — re-syncing the same window
inserts no duplicate transactions.

## Run it as a service

```bash
pip install -e ".[api]"
export OPEN_FINANCE_ARG_API_KEYS="a-key-for-your-app,another-for-a-second-app"   # required to lock it down
open-finance-arg serve                       # http://127.0.0.1:8000  (docs at /docs)
```

Apps authenticate with any configured key via `Authorization: Bearer <key>` or
`X-API-Key: <key>`. If `OPEN_FINANCE_ARG_API_KEYS` is unset the API runs in **open mode**
(no auth) and says so loudly — convenient locally, never for exposed deploys.

| method & path | returns |
|---|---|
| `GET /health` | liveness, version, connector count, auth mode (public) |
| `GET /connectors` | each connector's cadence + freshness |
| `GET /status` | per-connector staleness rows |
| `GET /accounts` | accounts (`?source=`, `?account_type=`) |
| `GET /transactions` | transactions, paged (`?source=&account_id=&currency=&since=&until=&limit=&offset=`) |
| `GET /holdings` | holdings / positions (`?source=`) |
| `GET /summary` | cash by currency, holdings value by currency, counts |
| `GET /syncs` | recent sync runs (`?source=&limit=`) |
| `POST /sync` | trigger a sync (`?connector=` repeatable); runs in the threadpool |

```bash
curl -H "X-API-Key: $KEY" http://127.0.0.1:8000/summary
curl -H "X-API-Key: $KEY" "http://127.0.0.1:8000/transactions?currency=USD&limit=20"
```

Interactive docs live at `/docs` (Swagger) and `/redoc`; the machine-readable
schema at `/openapi.json`. Other service env vars: `OPEN_FINANCE_ARG_DB_PATH`,
`OPEN_FINANCE_ARG_API_HOST`, `OPEN_FINANCE_ARG_API_PORT`, `OPEN_FINANCE_ARG_CORS_ORIGINS`.

Ready-to-run consumers are in [`examples/`](examples/): a dependency-free Python
client and a single-file HTML dashboard. Since it's plain HTTP+JSON with an
OpenAPI schema, you can generate a typed client for any language.

## Adding a connector

A connector is a tiny package that registers a `ConnectorSpec` built from pure
`Operation(build, parse)` pairs. Scaffold one and it's discovered automatically:

```bash
open-finance-arg new-connector acme          # writes ./open_finance_arg_acme/ (a pip-installable plugin)
# fill in build_*/parse_* in open_finance_arg_acme/open_finance_arg_acme/operations.py
pip install -e ./open_finance_arg_acme
export ACME_API_KEY=...            # the credential your load_settings() reads
open-finance-arg list                         # 'acme' now appears — no edits to this repo
```

The full contract, the models to emit, and how discovery works are in
[CONNECTORS.md](CONNECTORS.md).

## Connector gallery

Bundled connectors (maintained in this repo). **Third-party connectors** are
pip-installable plugins — [contribute one](CONTRIBUTING.md) and it's listed here
with your name.

| connector | source key(s) | transport | yields | enabled when | maintainer |
|---|---|---|---|---|---|
| **galicia** | `galicia` | curl replay (balances) + browser SSO (movements) | accounts, transactions | always (needs `GALICIA_*` + a Playwright login) | [@pedromarotta](https://github.com/pedromarotta) |
| **mercadopago** | `mp_a`, `mp_b` | API driver (`release_report` CSV) | account + transactions | per-account, when `MP_<X>_ACCESS_TOKEN` is set | [@pedromarotta](https://github.com/pedromarotta) |
| **ibkr** | `ibkr` | API driver (Flex Web Service, XML) | holdings, trades, cash, accounts | when `IBKR_FLEX_TOKEN` is set | [@pedromarotta](https://github.com/pedromarotta) |
| **belo** | `belo` | browser scrape (no public API) | crypto holdings | when `BELO_USER` is set | [@pedromarotta](https://github.com/pedromarotta) |
| _your connector_ | | | | | [add it →](CONTRIBUTING.md) |

A connector self-registers on import **only when configured**, so unconfigured
ones never error during a sync. `OPEN_FINANCE_ARG_ENABLED=galicia,mp_a` further narrows the
active set (unset = all configured connectors). Missing your bank? Open a
[connector request](https://github.com/pedromarotta/open-finance-arg/issues/new?template=connector_request.yml)
or build it — `open-finance-arg new-connector` scaffolds the whole thing.

Maturity, as of now:

- **mercadopago (`mp_a`)** — working; `release_report` (balance + all ARS
  movements) is verified against live data. **ARS only** — MP USD has no read API
  (a known gap).
- **galicia** — balances (`get_seccion_mis_cuentas`) verified over curl;
  movements are browser-driven (the SSO `tokenML` can't be replayed). Login is
  done by a real browser (the clave is RSA+AES client-encrypted), cookies are
  then lifted into a fast `curl_cffi` session.
- **ibkr** — code complete (two-step Flex flow, XML parser), covered by offline
  tests; needs a Flex token + query id to go live. See "Connecting IBKR" below.
- **belo** — parser written but response shape is inferred; needs a one-time
  headed capture (native-app-only, so a mitmproxy capture) before it's trusted.

## Architecture

Everything ships under the single `open_finance_arg` package (nothing pollutes
the top-level import namespace):

```
open_finance_arg/                  the service + public SDK
  __init__.py   stable SDK facade connectors import (ConnectorSpec, Operation, …)
  cli.py        list / sync / status / serve / new-connector
  service.py    connector-agnostic ops the API AND cli call (the MCP seam too)
  bootstrap.py  connector discovery: bundled + `open_finance_arg.connectors` entry points
  settings.py   service config (OPEN_FINANCE_ARG_API_KEYS, OPEN_FINANCE_ARG_DB_PATH, host/port, CORS)
  scaffold.py   `new-connector` plugin-package generator
  api/          FastAPI app: app.py, routes.py, deps.py (auth+DB), schemas.py
  core/
    registry.py   ConnectorSpec registry; cadence + enable logic
    operations.py Operation = (build, parse); run() funnel; multi-step drivers
    session.py    backend-agnostic HTTP: curl_cffi (TLS/JA3 impersonation) | httpx
    guard.py      read-only write-guard, runs on every request before the network
    models.py     Account / Transaction / Holding / MovementsPage (normalized)
    config.py     BaseSettings (transport knobs, shared by all connectors)
    errors.py     typed errors: Auth / Blocked / WriteGuard
  storage/
    db.py         SQLite connect + ordered schema migrations (no Alembic)
    repo.py       upserts + reads (list/filter/paginate) + freshness primitives
  sync/orchestrator.py  per-connector sync (isolated) + persist() + staleness sweep
  connectors/<name>/    bundled connectors (galicia, mercadopago, ibkr, belo)
    config.py     env-prefixed Settings + load_settings()
    operations.py build/parse pairs (pure, offline-testable) + REGISTRY
    fallback/     Playwright drivers for browser-transport ops (galicia, belo)
cli.py            backward-compatible shim -> open_finance_arg.cli
tools/            probes & capture helpers (har_to_request, redact_response, mp_probe…)
tests/            offline parse/build/guard/storage/sync/api tests + redacted fixtures
```

The two ideas that make it extensible:

1. **`Operation(build, parse)`** — `build` returns a pure `RequestSpec` (no I/O),
   `parse` turns a `Response` into normalized models (no I/O). Both are unit-tested
   against saved fixtures. Three transports: `curl`/`api` (single request),
   `browser` (Playwright driver), and a multi-step `driver` (e.g. MP report:
   POST create → poll → GET download; IBKR Flex: SendRequest → poll → statement).
2. **`ConnectorSpec`** — adding a connector is one `register()` call describing how
   to load its settings, build its session, and enumerate its operations. The same
   registry the REST API iterates is what an MCP server would iterate to expose each
   op as a tool. Connectors register whether they're bundled here or pip-installed
   as third-party plugins (via the `open_finance_arg.connectors` entry-point group).

## Setup

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[api]"     # core + REST service; use ".[dev]" for tests too
cp .env.example .env        # then fill in the connectors you use (stays local, gitignored)
```

For browser-transport connectors (galicia movements, belo):

```bash
pip install -e ".[fallback]" && playwright install chromium
```

## Connecting IBKR

IBKR uses the **Flex Web Service** — stateless GETs authenticated by a token, no
OAuth/cookies. The connector registers automatically once `IBKR_FLEX_TOKEN` is set.

1. In IBKR **Client Portal** → *Settings → Account Settings → Flex Web Service*:
   enable it and **generate a token** → `IBKR_FLEX_TOKEN` (≈1-year life).
2. Create a **Flex Query** (*Performance & Reports → Flex Queries → Activity*)
   including the sections you want — Open Positions, Trades, Cash Transactions,
   Cash Report — and note its **Query ID** → `IBKR_QUERY_ID`. The report's date
   window is defined in the query itself, not via the API.
3. Put both in `.env`, then:

```bash
python cli.py sync ibkr
python cli.py list          # confirm ibkr shows a recent "last ok sync"
```

The flow is read-only by nature (Flex only *generates* statements): SendRequest
returns a reference code, the connector polls until the statement is ready
(`ErrorCode 1019` = still generating), then parses positions → `Holding`s,
trades + cash transactions → `Transaction`s, and per-currency cash → `Account`s.

**History backfill (one-time).** A single Flex request is capped at 365 days, but
SendRequest accepts `fd`/`td` date overrides, so longer history is pulled as a
sequence of ≤365-day windows. To load everything back to account inception:

```bash
python scripts/ibkr_backfill.py --since 2024-12-20   # your account-open date
```

It walks oldest→newest, persisting each window's **transactions only** (positions
and cash balances are point-in-time snapshots — an old window's would clobber your
current holdings; the daily sync owns those). Idempotent: transactions dedupe by
`tradeID`/`transactionID`, so overlapping windows and re-runs never duplicate. It
respects Flex pacing (1 req/s, 10 req/min) and steps the To Date back if the latest
day's statement isn't finalized yet. Retention is ~2 years; older history needs the
XML statement import (not built).

**Scheduled daily sync.** A macOS LaunchAgent
(`~/Library/LaunchAgents/com.openfinancearg.ibkr-sync.plist`) runs `cli.py sync ibkr` once a
day at 09:00, logging to `logs/ibkr-sync.log`. Manage it with:

```bash
launchctl bootout  gui/$(id -u)/com.openfinancearg.ibkr-sync     # disable
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.openfinancearg.ibkr-sync.plist  # enable
```

## Galicia login (browser fallback)

Galicia encrypts the clave client-side (`login.js`, RSA+AES, per-session key) plus
a CSRF token and a device-fingerprint blob. Rather than reverse-engineer that, a
real browser performs the login (and any MFA); its cookies are lifted into the
fast `curl_cffi` session. The browser is used **only** to obtain cookies.

```bash
python scripts/explore.py login        # opens a browser; complete login by hand the first time
python scripts/explore.py list
python scripts/explore.py run get_seccion_mis_cuentas      # fast curl replay
python scripts/explore.py run get_movimientos_cuenta       # browser-driven (SSO)
```

Cookies are saved to `galicia.storage.json` (gitignored) and reused until they
expire. `GALICIA_BACKEND=httpx` switches backend; `GALICIA_PROXY` routes through
mitmproxy for inspection.

## Tests

All parse/build logic is pure and covered offline against redacted fixtures — no
network, no credentials needed:

```bash
pytest -q
```

## Contributing

Contributions — especially **new connectors** — are very welcome. The fastest
path: `open-finance-arg new-connector <name>` scaffolds an installable plugin; fill in two
pure functions and it's live. See **[CONTRIBUTING.md](CONTRIBUTING.md)** for the
full connector guide and PR checklist, **[CONNECTORS.md](CONNECTORS.md)** for the
SDK reference, and the [connector request](https://github.com/pedromarotta/open-finance-arg/issues/new?template=connector_request.yml)
template to ask for (or claim) a provider. Merged connectors are credited in the
gallery above.

By participating you agree to the [Code of Conduct](CODE_OF_CONDUCT.md). Security
issues: please report privately per the [Security Policy](SECURITY.md).

## Safety

- `.env`, `captures/`, `*.har`, `finance.db`, and `*.storage.json` are gitignored.
- Read-only is enforced in `guard.py`, not just by convention: paths that look
  mutating (`transfer`, `pago`, `send`, …) are refused even with `*_READ_ONLY=false`.
  Auth POSTs and report-generating POSTs are explicitly allowlisted.
- No third-party services, no telemetry — only each provider's own API and your
  local disk.
- The API is **single-tenant**: it exposes whatever is in your `finance.db`. Set
  `OPEN_FINANCE_ARG_API_KEYS` before binding to anything but localhost (open mode is logged
  loudly and is for local dev only), put TLS in front of it, and treat a key like
  a password. `POST /sync` is the only state-changing call and it only writes your
  own synced data — connectors still can't move money.
