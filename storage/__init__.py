"""Local SQLite persistence for the finance tracker (stdlib sqlite3, no ORM)."""

from .db import DB_PATH, connect, migrate, now_iso
from .repo import (
    connector_status,
    count_transactions,
    last_ok_sync,
    list_accounts,
    list_holdings,
    list_transactions,
    new_transactions_since,
    portfolio_summary,
    recent_syncs,
    record_sync,
    replace_holdings,
    stale_connectors,
    upsert_accounts,
    upsert_holdings,
    upsert_transactions,
)

__all__ = [
    "DB_PATH",
    "connect",
    "migrate",
    "now_iso",
    "upsert_accounts",
    "upsert_transactions",
    "upsert_holdings",
    "replace_holdings",
    "record_sync",
    "new_transactions_since",
    "last_ok_sync",
    "stale_connectors",
    # read / query surface
    "list_accounts",
    "list_transactions",
    "count_transactions",
    "list_holdings",
    "portfolio_summary",
    "recent_syncs",
    "connector_status",
]
