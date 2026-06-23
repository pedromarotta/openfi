"""sneak — local, read-only personal finance tracker CLI.

    python cli.py list                 # connectors, cadence, freshness
    python cli.py sync [connector...]  # sync all (or named) connectors into SQLite
    python cli.py status               # freshness / staleness report

Nothing is sent remotely; data lands in finance.db (gitignored). Connectors are
read-only by construction (see core/guard.py).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import connectors  # noqa: E402,F401  (registers connector specs on import)
from core.registry import enabled_connectors  # noqa: E402
from storage import connect, last_ok_sync, now_iso  # noqa: E402
from sync import check_staleness, sync_all  # noqa: E402


def _fmt_dur(seconds: float) -> str:
    if seconds < 3600:
        return f"{int(seconds // 60)}m"
    if seconds < 86_400:
        return f"{int(seconds // 3600)}h"
    return f"{int(seconds // 86_400)}d"


def _fmt_age(now: str, last: str | None) -> str:
    if not last:
        return "never"
    from datetime import datetime
    age = (datetime.fromisoformat(now) - datetime.fromisoformat(last)).total_seconds()
    return f"{_fmt_dur(age)} ago"


def cmd_list(_args) -> int:
    conn = connect()
    now = now_iso()
    print(f"{'connector':<14} {'cadence':<8} {'last ok sync':<14} {'staleness limit'}")
    for name, spec in enabled_connectors().items():
        last = last_ok_sync(conn, name)
        print(f"{name:<14} {spec.cadence:<8} {_fmt_age(now, last):<14} {_fmt_dur(spec.staleness_seconds())}")
    return 0


def cmd_sync(args) -> int:
    conn = connect()
    only = args.connectors or None
    results = sync_all(conn, only=only)
    for r in results:
        line = f"[{r.status:<5}] {r.source}: {r.counts}  (+{r.n_inserted} new txns)"
        if r.error:
            line += f"  ERROR: {r.error}"
        print(line)
    return 0 if all(r.status == "ok" for r in results) else 2


def cmd_status(_args) -> int:
    conn = connect()
    stale = check_staleness(conn)
    if not stale:
        print("All connectors fresh.")
        return 0
    print("STALE connectors (no successful sync within their limit):")
    for source, last, age, limit in stale:
        age_s = "never" if age is None else _fmt_dur(age)
        print(f"  {source}: last ok {last or 'never'} (age {age_s}, limit {_fmt_dur(limit)})")
    return 1


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="list connectors + freshness")
    p_sync = sub.add_parser("sync", help="sync connectors into SQLite")
    p_sync.add_argument("connectors", nargs="*", help="connector names (default: all enabled)")
    sub.add_parser("status", help="freshness / staleness report")

    args = ap.parse_args(argv)
    return {"list": cmd_list, "sync": cmd_sync, "status": cmd_status}[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
