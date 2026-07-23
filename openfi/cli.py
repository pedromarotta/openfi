"""openfi command-line entry point.

    openfi list                      connectors, cadence, freshness
    openfi sync [connector...]       sync all (or named) connectors into SQLite
    openfi status                    freshness / staleness report
    openfi serve [--host --port]     run the REST API (apps consume this)
    openfi new-connector <name>      scaffold a connector plugin package

Connectors are discovered from the bundled `connectors` package AND any installed
`openfi.connectors` entry-point plugins, so third-party connectors work without
touching this repo.
"""

from __future__ import annotations

import argparse
import sys

from . import service
from .scaffold import create_connector
from .settings import load_service_settings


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
    conn = service.open_db()
    print(f"{'connector':<16} {'cadence':<8} {'last ok sync':<14} "
          f"{'staleness limit':<16} {'health'}")
    for c in service.list_connectors(conn):
        health = "⚠ re-login needed" if c.get("needs_login") else ""
        print(f"{c['name']:<16} {c['cadence']:<8} "
              f"{_fmt_age(c['age_seconds']):<14} "
              f"{_fmt_dur(c['staleness_limit_seconds']):<16} {health}")
    return 0


def cmd_sync(args) -> int:
    service.ensure_connectors_loaded()
    conn = service.open_db()
    results = service.run_sync(conn, only=args.connectors or None)
    for r in results:
        line = f"[{r.status:<5}] {r.source}: {r.counts}  (+{r.n_inserted} new txns)"
        if r.error:
            line += f"  ERROR: {r.error}"
        print(line)
    return 0 if all(r.status == "ok" for r in results) else 2


def cmd_status(_args) -> int:
    service.ensure_connectors_loaded()
    conn = service.open_db()
    stale = [s for s in service.status(conn) if s["stale"]]
    if not stale:
        print("All connectors fresh.")
        return 0
    print("STALE connectors (no successful sync within their limit):")
    for s in stale:
        age = _fmt_age(s["age_seconds"])
        hint = "  ⚠ re-login needed" if s.get("needs_login") else ""
        print(f"  {s['source']}: last ok {s['last_ok_sync'] or 'never'} "
              f"(age {age}, limit {_fmt_dur(s['staleness_limit_seconds'])}){hint}")
        if s.get("needs_login") and s.get("last_error"):
            print(f"      last error: {s['last_error'][:100]}")
    return 1


def cmd_serve(args) -> int:
    import uvicorn

    from .api import create_app
    from .settings import ServiceSettings

    base = load_service_settings()
    host = args.host or base.host
    port = args.port or base.port
    settings = ServiceSettings(db_path=base.db_path, api_keys=base.api_keys,
                               host=host, port=port, cors_origins=base.cors_origins)
    if not settings.auth_enabled:
        print("WARNING: OPENFI_API_KEYS not set — API runs with NO auth (dev only).",
              file=sys.stderr)
    print(f"openfi API on http://{host}:{port}  (docs at /docs)")
    uvicorn.run(create_app(settings), host=host, port=port)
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

    p_new = sub.add_parser("new-connector", help="scaffold a connector plugin package")
    p_new.add_argument("name", help="connector name, e.g. 'acme'")
    p_new.add_argument("--dir", default=".", help="output directory (default: .)")

    args = ap.parse_args(argv)
    return {
        "list": cmd_list, "sync": cmd_sync, "status": cmd_status,
        "serve": cmd_serve, "new-connector": cmd_new_connector,
    }[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
