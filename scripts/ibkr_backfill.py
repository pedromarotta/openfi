"""One-shot IBKR history backfill.

The Flex Web Service caps each request at 365 days, but accepts fd/td date
overrides — so longer history is fetched as a sequence of <=365-day windows.
This walks [--since, today] oldest-first and persists each window's
TRANSACTIONS ONLY (trades + cash transactions). Open positions / cash balances
are deliberately skipped: those are point-in-time snapshots, and an old window's
snapshot would clobber your current holdings. The daily sync owns those.

Idempotent: transactions dedupe by external_id (tradeID/transactionID), so
overlapping windows and re-runs never duplicate.

    python scripts/ibkr_backfill.py --since 2024-12-20
    python scripts/ibkr_backfill.py --since 2024-12-20 --window-days 180

Respects the Flex pacing limit (a short pause between windows).
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from open_finance_arg.core.models import Transaction  # noqa: E402
from open_finance_arg.core.session import Response  # noqa: E402
from open_finance_arg.connectors.ibkr import operations as ibkr  # noqa: E402
from open_finance_arg.connectors.ibkr.config import load_settings  # noqa: E402
from open_finance_arg.storage import connect  # noqa: E402
from open_finance_arg.sync import orchestrator  # noqa: E402

_PAUSE_BETWEEN_WINDOWS_S = 8   # stay well under the 1 req/s, 10 req/min Flex pacing


def _parse_date(s: str) -> date:
    return datetime.strptime(s, "%Y-%m-%d").date()


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Backfill IBKR transaction history.")
    ap.add_argument("--since", required=True, type=_parse_date,
                    help="account inception / earliest date to fetch (YYYY-MM-DD)")
    ap.add_argument("--until", type=_parse_date, default=None,
                    help="latest date (YYYY-MM-DD); default today (UTC)")
    ap.add_argument("--window-days", type=int, default=ibkr._MAX_WINDOW_DAYS)
    ap.add_argument("--overlap-days", type=int, default=5)
    args = ap.parse_args(argv)

    until = args.until or datetime.now(timezone.utc).date()
    windows = ibkr.backfill_windows(args.since, until, args.window_days, args.overlap_days)
    print(f"Backfilling IBKR {args.since} .. {until} in {len(windows)} window(s):")

    settings = load_settings()
    settings.require("flex_token", "query_id")
    conn = connect()
    session = orchestrator_session = None
    total_new = 0
    try:
        from open_finance_arg.connectors.ibkr import _build_session  # the spec's session builder
        session = _build_session(settings)
        for i, (fd, td) in enumerate(windows, 1):
            print(f"  [{i}/{len(windows)}] {fd}..{td} … ", end="", flush=True)
            raw = ibkr.flex_statement_driver(session, settings, {"fd": fd, "td": td})
            batch = ibkr.parse_flex(Response(200, {}, raw, "backfill://"))
            txns = [m for m in batch if isinstance(m, Transaction)]
            _, inserted = orchestrator.persist(conn, "ibkr", [txns])
            total_new += len(inserted)
            print(f"{len(txns)} txns in window, +{len(inserted)} new")
            if i < len(windows):
                time.sleep(_PAUSE_BETWEEN_WINDOWS_S)
    finally:
        if session is not None:
            try:
                session.close()
            except Exception:
                pass
    print(f"Done. {total_new} new transactions inserted (existing ones deduped).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
