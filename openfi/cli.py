"""openfi command-line entry point.

    openfi list                      connectors, cadence, freshness
    openfi sync [connector...]       sync all (or named) connectors into SQLite
    openfi status                    freshness / staleness report
    openfi serve [--host --port]     run the REST API + dashboard (apps consume this)
    openfi demo [--port]             look around with made-up data (./demo.db)
    openfi new-connector <name>      scaffold a connector plugin package

Connectors are discovered from the bundled `connectors` package AND any installed
`openfi.connectors` entry-point plugins, so third-party connectors work without
touching this repo.
"""

from __future__ import annotations

import argparse
import logging
import sys

from dotenv import find_dotenv, load_dotenv

from . import service
from .core.registry import CONNECTORS, enabled_connectors
from .scaffold import create_connector
from .settings import LOCAL_HOSTS, ServiceSettings, load_service_settings
from .storage import repo

_NO_CONNECTORS = ("No connectors configured. Copy .env.example to .env and fill in an "
                  "account, or run `openfi demo` to look around.")
_NEEDS_API = 'The API and dashboard need an extra: pip install -e ".[api]"'
_NEEDS_BROWSER = """This login needs a browser:
  pip install -e ".[fallback]"
  playwright install chromium"""


def _fmt_dur(seconds: float) -> str:
    if seconds < 3600:
        return f"{int(seconds // 60)}m"
    if seconds < 86_400:
        return f"{int(seconds // 3600)}h"
    return f"{int(seconds // 86_400)}d"


def _fmt_age(age_seconds: float | None) -> str:
    return "never" if age_seconds is None else f"{_fmt_dur(age_seconds)} ago"


def cmd_list(_args) -> int:
    service.ensure_connectors_loaded()
    if not enabled_connectors():
        print(_NO_CONNECTORS)
        return 0
    conn = service.open_db()
    print(f"{'connector':<16} {'cadence':<8} {'last ok sync':<14} {'staleness limit'}")
    for c in service.list_connectors(conn):
        print(f"{c['name']:<16} {c['cadence']:<8} "
              f"{_fmt_age(c['age_seconds']):<14} {_fmt_dur(c['staleness_limit_seconds'])}")
    return 0


def cmd_sync(args) -> int:
    service.ensure_connectors_loaded()
    enabled = enabled_connectors()
    unknown = [c for c in args.connectors if c not in enabled]
    if unknown:
        print(f"Unknown connector: {', '.join(unknown)}. "
              f"Available: {', '.join(enabled) or 'none'}", file=sys.stderr)
    if not enabled:
        print(_NO_CONNECTORS)
    if unknown or not enabled:
        return 2 if unknown else 1
    conn = service.open_db()
    results = service.run_sync(conn, only=args.connectors or None)
    for r in results:
        line = f"[{r.status:<5}] {r.source}: {r.counts}  (+{r.n_inserted} new txns)"
        if r.error:
            line += f"  ERROR: {r.error}"
        print(line)
    if any("No module named 'playwright'" in (r.error or "") for r in results):
        print(_NEEDS_BROWSER, file=sys.stderr)
    return 0 if all(r.status == "ok" for r in results) else 2


def cmd_status(_args) -> int:
    service.ensure_connectors_loaded()
    if not enabled_connectors():
        print(_NO_CONNECTORS)
        return 0
    conn = service.open_db()
    stale = [s for s in service.status(conn) if s["stale"]]
    if not stale:
        print("All connectors fresh.")
        return 0
    print("STALE connectors (no successful sync within their limit):")
    for s in stale:
        age = _fmt_age(s["age_seconds"])
        print(f"  {s['source']}: last ok {s['last_ok_sync'] or 'never'} "
              f"(age {age}, limit {_fmt_dur(s['staleness_limit_seconds'])})")
    return 1


def _import_uvicorn():
    """uvicorn, or None when the [api] extra isn't installed."""
    try:
        import fastapi  # noqa: F401
        import uvicorn
    except ImportError:
        return None
    return uvicorn


def cmd_serve(args) -> int:
    uvicorn = _import_uvicorn()
    if uvicorn is None:
        print(_NEEDS_API, file=sys.stderr)
        return 1
    from .api import create_app

    base = load_service_settings()
    host = args.host or base.host
    port = args.port or base.port
    settings = ServiceSettings(db_path=base.db_path, api_keys=base.api_keys,
                               host=host, port=port, cors_origins=base.cors_origins)
    if not settings.auth_enabled:
        if host not in LOCAL_HOSTS:
            print(f"Not starting on {host} without a login: other machines could read your "
                  f"data. Set OPENFI_API_KEYS first.", file=sys.stderr)
            return 1
        print("WARNING: OPENFI_API_KEYS not set — API runs with NO auth (this machine only).",
              file=sys.stderr)
    print(f"openfi on http://{host}:{port}  (API docs at /docs)")
    uvicorn.run(create_app(settings), host=host, port=port)
    return 0


def _print_overview(conn) -> None:
    summary = repo.portfolio_summary(conn)
    for title, key in (("Cash", "cash_by_currency"), ("Holdings", "holdings_value_by_currency")):
        print(title)
        for currency, value in summary[key].items():
            print(f"  {currency} {value:>14,.2f}")
    print("Accounts")
    for a in repo.list_accounts(conn):
        print(f"  {a.source:<12} {a.kind:<10} {a.currency} {a.balance:>14,.2f}")
    print("Last transactions")
    for t in repo.list_transactions(conn, limit=5):
        print(f"  {t.date}  {t.source:<12} {t.description:<18} {t.currency} {t.amount:>12,.2f}")


def cmd_demo(args) -> int:
    from . import demo

    # Always this file, never the configured one: made-up rows must not mix with yours.
    settings = ServiceSettings(db_path="demo.db", port=args.port)
    conn = service.open_db(settings.db_path)
    demo.load(conn)
    print("Made-up data, stored in ./demo.db\n")
    _print_overview(conn)
    conn.close()

    uvicorn = _import_uvicorn()
    if uvicorn is None:
        print(f"\n{_NEEDS_API}")
        return 0
    from .api import create_app

    logging.getLogger("openfi.api").setLevel(logging.ERROR)     # made-up data needs no login
    app = create_app(settings)
    CONNECTORS.clear()      # so POST /sync can't pull a real account into demo.db
    print(f"\nDashboard on http://{settings.host}:{settings.port}  (Ctrl+C to stop)", flush=True)
    uvicorn.run(app, host=settings.host, port=settings.port)
    return 0


def cmd_new_connector(args) -> int:
    root = create_connector(args.name, args.dir)
    print(f"Created connector plugin at {root}")
    print("Next:")
    print(f"  1. Implement build_*/parse_* in {root.name}/{root.name}/operations.py")
    print(f"  2. pip install -e {root}")
    print("  3. openfi list   # it appears once its credential env var is set")
    return 0


def main(argv: list[str] | None = None) -> int:
    # First, so the .env of the folder you run in wins over any the connectors find.
    load_dotenv(find_dotenv(usecwd=True))
    argv = sys.argv[1:] if argv is None else argv
    ap = argparse.ArgumentParser(prog="openfi", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("list", help="list connectors + freshness")
    p_sync = sub.add_parser("sync", help="sync connectors into SQLite")
    p_sync.add_argument("connectors", nargs="*", help="connector names (default: all)")
    sub.add_parser("status", help="freshness / staleness report")

    p_serve = sub.add_parser("serve", help="run the REST API")
    p_serve.add_argument("--host", default=None, help="bind host (default 127.0.0.1)")
    p_serve.add_argument("--port", type=int, default=None, help="bind port (default 8000)")

    p_demo = sub.add_parser("demo", help="look around with made-up data")
    p_demo.add_argument("--port", type=int, default=8000, help="bind port (default 8000)")

    p_new = sub.add_parser("new-connector", help="scaffold a connector plugin package")
    p_new.add_argument("name", help="connector name, e.g. 'acme'")
    p_new.add_argument("--dir", default=".", help="output directory (default: .)")

    args = ap.parse_args(argv)
    return {
        "list": cmd_list, "sync": cmd_sync, "status": cmd_status,
        "serve": cmd_serve, "demo": cmd_demo, "new-connector": cmd_new_connector,
    }[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
