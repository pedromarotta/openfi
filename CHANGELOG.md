# Changelog

All notable changes to this project are documented here. The format is based on
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project aims to
follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
- Community infrastructure: CI (ruff + pytest on Python 3.11–3.13), PyPI release
  workflow (trusted publishing), issue/PR templates, `CONTRIBUTING.md`,
  `CODE_OF_CONDUCT.md`, `SECURITY.md`.
- `examples/` — a dependency-free Python client and a single-file HTML dashboard
  that consume the REST API.
- Connector gallery in the README (credits contributed connectors).

## [0.2.0] — 2026-07-13

### Added
- **REST API** (`open-finance-arg serve`, FastAPI): read endpoints for accounts,
  transactions (filter + paginate), holdings, summary, connectors, status, and
  sync runs, plus `POST /sync`. API-key auth (Bearer / `X-API-Key`) with an
  open-mode fallback; OpenAPI docs at `/docs`.
- **Connector plugin SDK**: the top-level `open-finance-arg` package re-exports the stable
  connector contract; third-party connectors are discovered via the
  `open_finance_arg.connectors` entry-point group alongside the bundled ones.
- **`open-finance-arg new-connector`** scaffolds an installable connector plugin package.
- Unified `open-finance-arg` CLI: `list` / `sync` / `status` / `serve` / `new-connector`
  (the old `python cli.py …` still works as a shim).
- Read/query layer in `storage/repo.py` (list/filter/paginate + portfolio summary).
- Packaging: distributable project, `[api]` / `[fallback]` / `[dev]` extras,
  Dockerfile.

## [0.1.0]

### Added
- Initial local, read-only, multi-connector finance aggregator with a CLI
  (`list` / `sync` / `status`), SQLite storage, and connectors for Galicia,
  Mercado Pago, IBKR, and Belo. MIT licensed.
