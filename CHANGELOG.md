# Changelog

All notable changes to this project are documented here. The format is based on
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project aims to
follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
- Community infrastructure: CI (ruff + pytest on Python 3.11–3.13), PyPI release
  workflow (trusted publishing), issue/PR templates, `CONTRIBUTING.md`,
  `CODE_OF_CONDUCT.md`, `SECURITY.md`.
- `examples/` — a dependency-free Python client that consumes the REST API.
- `openfi demo`: look around with made-up data, in its own `demo.db`.
- `openfi serve` shows a one-page dashboard at `/`.
- `Operation(read_post=True)` marks a POST that only fetches data, and
  `HoldingsSnapshot` lets a connector say a source holds nothing.
- Connector gallery in the README (credits contributed connectors).

### Changed
- The write-guard now refuses every POST that isn't a login, a known report or marked
  as a read. Connectors that read with POST must set `read_post=True` on the operation,
  or pass `read_post_ok=True` to `session.request` in a driver.
- Galicia turns on only when its three credentials are set, and the first sync opens
  a browser to log in.
- Without `OPENFI_API_KEYS`, `openfi serve` only starts on this machine, only answers
  to it, and refuses a `POST /sync` sent by another site.
- `OPENFI_DB_PATH` and the `.env` of the current folder apply to every command.
- New databases and cookie files are readable only by you.
- `storage.upsert_*` and `replace_holdings` no longer commit; the caller does.

### Fixed
- `openfi sync` on a fresh install failed with an ImportError.
- Identical movements, and the same movement in two accounts, were stored once.
- Sold-out IBKR positions stayed when the statement came back with none.
- A failed sync could leave holdings half replaced, and one failing operation threw
  away what the others had fetched.
- A Mercado Pago report with unexpected columns blanked the balance; now it's an error.
- An expired token or a server error could count as a good sync. A response with status
  400 or above is now an error.
- An IBKR sync failed when Flex answered "try again shortly" (busy server, rate limit,
  data not ready), and a slow statement hit the rate limit by itself.
- A rejected Galicia password was submitted twice in one sync, and the cookies of the
  failed login were saved.
- Galicia balances could go stale with the sync marked ok when the session had expired.
- When Mercado Pago's report list failed, an old report could be imported as the new one.
- The Dockerfile copied folders that don't exist.

## [0.2.0] — 2026-07-13

### Added
- **REST API** (`openfi serve`, FastAPI): read endpoints for accounts,
  transactions (filter + paginate), holdings, summary, connectors, status, and
  sync runs, plus `POST /sync`. API-key auth (Bearer / `X-API-Key`) with an
  open-mode fallback; OpenAPI docs at `/docs`.
- **Connector plugin SDK**: the top-level `openfi` package re-exports the stable
  connector contract; third-party connectors are discovered via the
  `openfi.connectors` entry-point group alongside the bundled ones.
- **`openfi new-connector`** scaffolds an installable connector plugin package.
- Unified `openfi` CLI: `list` / `sync` / `status` / `serve` / `new-connector`
  (the old `python cli.py …` still works as a shim).
- Read/query layer in `storage/repo.py` (list/filter/paginate + portfolio summary).
- Packaging: distributable project, `[api]` / `[fallback]` / `[dev]` extras,
  Dockerfile.

## [0.1.0]

### Added
- Initial local, read-only, multi-connector finance aggregator with a CLI
  (`list` / `sync` / `status`), SQLite storage, and connectors for Galicia,
  Mercado Pago, IBKR, and Belo. MIT licensed.
