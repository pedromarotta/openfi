# sneak

Local, **read-only** personal finance aggregator. It pulls balances,
transactions, and holdings from several Argentine banks / wallets / brokers into
one local SQLite file (`finance.db`). Credentials live in a gitignored `.env`.
Nothing is ever sent remotely — it talks only to each provider's own API (and
your local disk).

> Personal-use automation against **your own** accounts. Read-only by design: a
> write-guard (`core/guard.py`) refuses anything that looks state-mutating
> (transfers, payments) — even if you flip `*_READ_ONLY=false`.

## What it does

```bash
python cli.py list      # connectors, cadence, last successful sync, staleness limit
python cli.py sync      # sync all enabled connectors into finance.db
python cli.py sync ibkr mp_a   # sync only the named connectors
python cli.py status    # which connectors are stale (no recent OK sync)
```

`sync` runs each connector in isolation (one failure never aborts the others),
records every run in `sync_runs`, and upserts results idempotently — re-syncing
the same window inserts no duplicate transactions.

## Connectors

| connector | source key(s) | transport | yields | enabled when |
|---|---|---|---|---|
| **galicia** | `galicia` | curl replay (balances) + browser SSO (movements) | accounts, transactions | always (needs `GALICIA_*` + a Playwright login) |
| **mercadopago** | `mp_a`, `mp_b` | API driver (`release_report` CSV) | account + transactions | per-account, when `MP_<X>_ACCESS_TOKEN` is set |
| **ibkr** | `ibkr` | API driver (Flex Web Service, XML) | holdings, trades, cash, accounts | when `IBKR_FLEX_TOKEN` is set |
| **belo** | `belo` | browser scrape (no public API) | crypto holdings | when `BELO_USER` is set |

A connector self-registers on import **only when configured**, so unconfigured
ones never error during a sync. `SNEAK_ENABLED=galicia,mp_a` further narrows the
active set (unset = all configured connectors).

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

```
cli.py                  list / sync / status
sync/orchestrator.py    per-connector sync (isolated) + persist() + staleness sweep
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
  repo.py       upserts + freshness primitives (last_ok_sync, stale_connectors)
connectors/<name>/
  config.py     env-prefixed Settings + load_settings()
  operations.py build/parse pairs (pure, offline-testable) + REGISTRY
  fallback/     Playwright drivers for browser-transport ops (galicia, belo)
tools/          probes & capture helpers (har_to_request, redact_response, mp_probe…)
tests/          offline parse/build/guard/storage/sync tests + redacted fixtures
```

The two ideas that make it extensible:

1. **`Operation(build, parse)`** — `build` returns a pure `RequestSpec` (no I/O),
   `parse` turns a `Response` into normalized models (no I/O). Both are unit-tested
   against saved fixtures. Three transports: `curl`/`api` (single request),
   `browser` (Playwright driver), and a multi-step `driver` (e.g. MP report:
   POST create → poll → GET download; IBKR Flex: SendRequest → poll → statement).
2. **`ConnectorSpec`** — adding a connector is one `register()` call describing how
   to load its settings, build its session, and enumerate its operations. The same
   registry is what a future MCP server would iterate to expose each op as a tool.

## Setup

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # then fill in the connectors you use (stays local, gitignored)
```

For browser-transport connectors (galicia movements, belo):

```bash
pip install playwright && playwright install chromium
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
(`~/Library/LaunchAgents/com.sneak.ibkr-sync.plist`) runs `cli.py sync ibkr` once a
day at 09:00, logging to `logs/ibkr-sync.log`. Manage it with:

```bash
launchctl bootout  gui/$(id -u)/com.sneak.ibkr-sync     # disable
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.sneak.ibkr-sync.plist  # enable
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

## Safety

- `.env`, `captures/`, `*.har`, `finance.db`, and `*.storage.json` are gitignored.
- Read-only is enforced in `guard.py`, not just by convention: paths that look
  mutating (`transfer`, `pago`, `send`, …) are refused even with `*_READ_ONLY=false`.
  Auth POSTs and report-generating POSTs are explicitly allowlisted.
- No third-party services, no telemetry — only each provider's own API and your
  local disk.
