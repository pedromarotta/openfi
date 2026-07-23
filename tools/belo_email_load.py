"""Load Belo receipt emails (a JSON list of Gmail-style dicts) into finance.db.

Each item needs at least {subject, snippet} (htmlBody optional, gives the stable
operation id). Parses via the pure email_parser and persists as source "belo"
transactions through the normal orchestrator path (idempotent dedupe).

    python tools/belo_email_load.py <emails.json>

This is the prototype fetch->load bridge. In production the fetch is a Gmail-API
driver with the user's OAuth token; the parser + persistence here are unchanged.
"""

from __future__ import annotations

import json
import sys

from openfi.connectors.belo.email_parser import parse_operation_email
from openfi.service import open_db
from openfi.storage import db, repo
from openfi.sync.orchestrator import persist


def main(path: str) -> int:
    msgs = json.loads(open(path, encoding="utf-8").read())
    txns = [t for m in msgs if (t := parse_operation_email(m)) is not None]
    print(f"parsed {len(txns)}/{len(msgs)} emails into transactions")
    conn = open_db()
    started = db.now_iso()
    counts, inserted = persist(conn, "belo", [txns], started)
    repo.record_sync(conn, "belo", started, db.now_iso(), "ok", counts, None)
    print(f"persisted: {counts}  (+{len(inserted)} new)")
    # quick summary by currency
    rows = conn.execute(
        "SELECT currency, COUNT(*), ROUND(SUM(amount),2) FROM transactions "
        "WHERE source='belo' GROUP BY currency ORDER BY 2 DESC").fetchall()
    print("belo transactions by currency (count, net amount):")
    for cur, n, net in rows:
        print(f"  {cur or '?':<6} {n:>4}   net {net}")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("usage: python tools/belo_email_load.py <emails.json>", file=sys.stderr)
        raise SystemExit(1)
    raise SystemExit(main(sys.argv[1]))
