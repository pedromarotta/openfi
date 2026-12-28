"""SQLite connection + schema migrations.

The schema is defined as an ordered list of idempotent migration callables keyed
by `schema_meta.version` (no Alembic). `connect()` runs `migrate()` every time,
so opening the DB always brings it to the latest version. DDL lives here (single
source of truth) rather than a separate .sql file to avoid drift.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

# The default store lives in the current working directory — NOT inside the
# installed package. Override with OPENFI_DB_PATH (see settings) or by
# passing a path to connect().
DB_PATH = Path("finance.db")


def now_iso() -> str:
    """UTC timestamp, ISO-8601, second precision — the canonical time string."""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(db_path: Path | str | None = None, *,
            check_same_thread: bool = True) -> sqlite3.Connection:
    """Open (creating if needed) the finance DB, configured and migrated.

    Pass `:memory:` or a temp path in tests. `check_same_thread=False` lets the
    API reuse a per-request connection across the ASGI threadpool's threads (each
    request still gets its own connection, so there's no cross-request sharing).
    """
    target = ":memory:" if db_path == ":memory:" else str(db_path or DB_PATH)
    if target != ":memory:" and not Path(target).exists():
        Path(target).touch(mode=0o600)      # account data: only this user can read it
    conn = sqlite3.connect(target, check_same_thread=check_same_thread)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    if target != ":memory:":
        conn.execute("PRAGMA journal_mode = WAL")
    migrate(conn)
    return conn


# ---------------------------------------------------------------------------
# Migrations
# ---------------------------------------------------------------------------
def _m001_initial(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS accounts (
            source        TEXT NOT NULL,
            external_id   TEXT NOT NULL,
            kind          TEXT,
            account_type  TEXT DEFAULT 'fiat',
            currency      TEXT,
            number        TEXT,
            alias         TEXT,
            cbu           TEXT,
            balance       REAL,
            raw           TEXT,
            updated_at    TEXT NOT NULL,
            PRIMARY KEY (source, external_id)
        );

        CREATE TABLE IF NOT EXISTS transactions (
            source        TEXT NOT NULL,
            external_id   TEXT NOT NULL,
            account_id    TEXT,
            date          TEXT,
            description   TEXT,
            amount        REAL NOT NULL,
            currency      TEXT,
            balance_after REAL,
            raw           TEXT,
            first_seen_at TEXT NOT NULL,
            PRIMARY KEY (source, external_id)
        );
        CREATE INDEX IF NOT EXISTS ix_txn_first_seen ON transactions(first_seen_at);
        CREATE INDEX IF NOT EXISTS ix_txn_acct ON transactions(source, account_id, date);

        CREATE TABLE IF NOT EXISTS holdings (
            source        TEXT NOT NULL,
            account_id    TEXT NOT NULL,
            symbol        TEXT NOT NULL,
            asset_class   TEXT,
            quantity      REAL,
            currency      TEXT,
            avg_cost      REAL,
            market_price  REAL,
            market_value  REAL,
            unrealized_pl REAL,
            as_of         TEXT,
            raw           TEXT,
            updated_at    TEXT NOT NULL,
            PRIMARY KEY (source, account_id, symbol)
        );

        CREATE TABLE IF NOT EXISTS sync_runs (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            source         TEXT NOT NULL,
            started_at     TEXT NOT NULL,
            finished_at    TEXT,
            status         TEXT NOT NULL,
            n_accounts     INTEGER DEFAULT 0,
            n_transactions INTEGER DEFAULT 0,
            n_holdings     INTEGER DEFAULT 0,
            error          TEXT
        );
        CREATE INDEX IF NOT EXISTS ix_sync_source ON sync_runs(source, started_at);
        """
    )


MIGRATIONS = [_m001_initial]


def _current_version(conn: sqlite3.Connection) -> int:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_meta (key TEXT PRIMARY KEY, value TEXT)"
    )
    row = conn.execute("SELECT value FROM schema_meta WHERE key = 'version'").fetchone()
    return int(row[0]) if row else 0


def _set_version(conn: sqlite3.Connection, v: int) -> None:
    conn.execute(
        "INSERT INTO schema_meta(key, value) VALUES('version', ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (str(v),),
    )


def migrate(conn: sqlite3.Connection) -> None:
    v = _current_version(conn)
    for i, fn in enumerate(MIGRATIONS[v:], start=v):
        fn(conn)
        _set_version(conn, i + 1)
    conn.commit()
