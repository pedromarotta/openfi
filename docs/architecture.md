# Architecture

Everything ships under the single `openfi` package (nothing pollutes
the top-level import namespace):

```
openfi/                  the service + public SDK
  __init__.py   stable SDK facade connectors import (ConnectorSpec, Operation, …)
  cli.py        list / sync / status / serve / demo / new-connector
  demo.py       made-up data for `openfi demo` (stored in ./demo.db)
  service.py    connector-agnostic ops the API AND cli call (the MCP seam too)
  bootstrap.py  connector discovery: bundled + `openfi.connectors` entry points
  settings.py   service config (OPENFI_API_KEYS, OPENFI_DB_PATH, host/port, CORS)
  scaffold.py   `new-connector` plugin-package generator
  api/          FastAPI app: app.py, routes.py, deps.py (auth+DB), schemas.py,
                dashboard.html (served at /)
  core/
    registry.py   ConnectorSpec registry; cadence + enable logic
    operations.py Operation = (build, parse); run() funnel; multi-step drivers
    session.py    backend-agnostic HTTP: curl_cffi (TLS/JA3 impersonation) | httpx
    guard.py      read-only write-guard, runs on every Session request before the network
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
cli.py            backward-compatible shim -> openfi.cli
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
   as third-party plugins (via the `openfi.connectors` entry-point group).
