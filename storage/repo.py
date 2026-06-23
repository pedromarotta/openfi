"""Repository functions: normalized models <-> SQLite rows.

- accounts / holdings are snapshot upserts (latest state wins).
- transactions are insert-or-ignore (history is immutable); `first_seen_at` is
  set only on first insert and drives alerting. `upsert_transactions` returns the
  rows actually inserted so the caller can alert on genuinely-new movements.
- freshness primitives (`last_ok_sync`, `stale_connectors`) are the single source
  of truth the dashboard / poll runner / alerts read.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from typing import Iterable

from core.models import Account, Holding, Transaction

from .db import now_iso


def _json(obj) -> str:
    return json.dumps(obj or {}, ensure_ascii=False, default=str)


def upsert_accounts(conn: sqlite3.Connection, accounts: Iterable[Account],
                    now: str | None = None) -> int:
    now = now or now_iso()
    n = 0
    for a in accounts:
        conn.execute(
            """
            INSERT INTO accounts (source, external_id, kind, account_type, currency,
                                  number, alias, cbu, balance, raw, updated_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(source, external_id) DO UPDATE SET
                kind=excluded.kind, account_type=excluded.account_type,
                currency=excluded.currency, number=excluded.number,
                alias=excluded.alias, cbu=excluded.cbu, balance=excluded.balance,
                raw=excluded.raw, updated_at=excluded.updated_at
            """,
            (a.source, a.id, a.kind, a.account_type, a.currency, a.number,
             a.alias, a.cbu, a.balance, _json(a.raw), now),
        )
        n += 1
    conn.commit()
    return n


def upsert_transactions(conn: sqlite3.Connection, txns: Iterable[Transaction],
                        now: str | None = None) -> list[Transaction]:
    """Insert new transactions (ignore dupes by (source, external_id)).

    Returns the subset actually inserted. Each txn must have `source` and
    `external_id` set by the caller (the orchestrator stamps these)."""
    now = now or now_iso()
    inserted: list[Transaction] = []
    for t in txns:
        if not t.external_id:
            raise ValueError(f"transaction missing external_id: {t!r}")
        cur = conn.execute(
            """
            INSERT OR IGNORE INTO transactions
                (source, external_id, account_id, date, description, amount,
                 currency, balance_after, raw, first_seen_at)
            VALUES (?,?,?,?,?,?,?,?,?,?)
            """,
            (t.source, t.external_id, t.account_id, t.date, t.description,
             t.amount, t.currency, t.balance_after, _json(t.raw), now),
        )
        if cur.rowcount == 1:
            inserted.append(t)
    conn.commit()
    return inserted


def upsert_holdings(conn: sqlite3.Connection, holdings: Iterable[Holding],
                    now: str | None = None) -> int:
    now = now or now_iso()
    n = 0
    for h in holdings:
        conn.execute(
            """
            INSERT INTO holdings (source, account_id, symbol, asset_class, quantity,
                                  currency, avg_cost, market_price, market_value,
                                  unrealized_pl, as_of, raw, updated_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(source, account_id, symbol) DO UPDATE SET
                asset_class=excluded.asset_class, quantity=excluded.quantity,
                currency=excluded.currency, avg_cost=excluded.avg_cost,
                market_price=excluded.market_price, market_value=excluded.market_value,
                unrealized_pl=excluded.unrealized_pl, as_of=excluded.as_of,
                raw=excluded.raw, updated_at=excluded.updated_at
            """,
            (h.source, h.account_id, h.symbol, h.asset_class, h.quantity, h.currency,
             h.avg_cost, h.market_price, h.market_value, h.unrealized_pl,
             h.as_of, _json(h.raw), now),
        )
        n += 1
    conn.commit()
    return n


def replace_holdings(conn: sqlite3.Connection, source: str, holdings: Iterable[Holding],
                     now: str | None = None) -> int:
    """Replace the full holdings snapshot for `source`: delete the source's rows,
    then upsert the new set. This drops positions that are no longer held (a plain
    upsert would leave a sold-out position lingering forever). Call only when the
    batch is a complete current snapshot — not for transactions-only backfills."""
    conn.execute("DELETE FROM holdings WHERE source = ?", (source,))
    return upsert_holdings(conn, holdings, now)


def record_sync(conn: sqlite3.Connection, source: str, started_at: str,
                finished_at: str, status: str, counts: dict | None = None,
                error: str | None = None) -> int:
    counts = counts or {}
    cur = conn.execute(
        """
        INSERT INTO sync_runs (source, started_at, finished_at, status,
                               n_accounts, n_transactions, n_holdings, error)
        VALUES (?,?,?,?,?,?,?,?)
        """,
        (source, started_at, finished_at, status,
         counts.get("accounts", 0), counts.get("transactions", 0),
         counts.get("holdings", 0), error),
    )
    conn.commit()
    return cur.lastrowid


def _row_to_txn(r: sqlite3.Row) -> Transaction:
    return Transaction(
        date=r["date"] or "", description=r["description"] or "",
        amount=r["amount"], currency=r["currency"] or "",
        balance_after=r["balance_after"],
        raw=json.loads(r["raw"]) if r["raw"] else {},
        source=r["source"], external_id=r["external_id"], account_id=r["account_id"],
    )


def new_transactions_since(conn: sqlite3.Connection, since_iso: str,
                           source: str | None = None) -> list[Transaction]:
    """Transactions first ingested after `since_iso` (ingestion-time, so late-
    arriving movements are never missed)."""
    if source:
        rows = conn.execute(
            "SELECT * FROM transactions WHERE first_seen_at > ? AND source = ? "
            "ORDER BY first_seen_at", (since_iso, source)).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM transactions WHERE first_seen_at > ? ORDER BY first_seen_at",
            (since_iso,)).fetchall()
    return [_row_to_txn(r) for r in rows]


def last_ok_sync(conn: sqlite3.Connection, source: str) -> str | None:
    """Most recent finished_at for a successful sync of `source`, or None."""
    row = conn.execute(
        "SELECT MAX(finished_at) FROM sync_runs WHERE source = ? AND status = 'ok'",
        (source,)).fetchone()
    return row[0] if row and row[0] else None


def stale_connectors(conn: sqlite3.Connection, now: str,
                     limits: dict[str, int]) -> list[tuple[str, str | None, float | None, int]]:
    """Connectors whose time since last OK sync exceeds their staleness limit.

    `limits` maps source -> max allowed age in seconds. Returns
    (source, last_ok_iso|None, age_seconds|None, limit_seconds); a connector that
    has never synced OK is reported with age=None (treated as stale).
    """
    now_dt = datetime.fromisoformat(now)
    out = []
    for source, limit in limits.items():
        last = last_ok_sync(conn, source)
        if last is None:
            out.append((source, None, None, limit))
            continue
        age = (now_dt - datetime.fromisoformat(last)).total_seconds()
        if age > limit:
            out.append((source, last, age, limit))
    return out
