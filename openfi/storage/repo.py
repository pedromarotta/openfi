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

from openfi.core.models import Account, Holding, Transaction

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


def _row_to_account(r: sqlite3.Row) -> Account:
    return Account(
        id=r["external_id"], kind=r["kind"] or "", currency=r["currency"] or "",
        number=r["number"] or "", alias=r["alias"], cbu=r["cbu"], balance=r["balance"],
        raw=json.loads(r["raw"]) if r["raw"] else {},
        source=r["source"], account_type=r["account_type"] or "fiat",
    )


def _row_to_holding(r: sqlite3.Row) -> Holding:
    return Holding(
        source=r["source"], account_id=r["account_id"], symbol=r["symbol"],
        quantity=r["quantity"], asset_class=r["asset_class"] or "crypto",
        currency=r["currency"] or "", avg_cost=r["avg_cost"],
        market_price=r["market_price"], market_value=r["market_value"],
        unrealized_pl=r["unrealized_pl"], as_of=r["as_of"],
        raw=json.loads(r["raw"]) if r["raw"] else {},
    )


# ---------------------------------------------------------------------------
# Read / query surface (what the service layer + API expose).
# ---------------------------------------------------------------------------
def list_accounts(conn: sqlite3.Connection, source: str | None = None,
                  account_type: str | None = None) -> list[Account]:
    """All accounts, newest-updated first, optionally filtered by source/type."""
    where: list[str] = []
    args: list = []
    if source:
        where.append("source = ?")
        args.append(source)
    if account_type:
        where.append("account_type = ?")
        args.append(account_type)
    clause = f"WHERE {' AND '.join(where)}" if where else ""
    rows = conn.execute(
        f"SELECT * FROM accounts {clause} ORDER BY source, external_id", args).fetchall()
    return [_row_to_account(r) for r in rows]


def _txn_filter(source: str | None, account_id: str | None, currency: str | None,
                since: str | None, until: str | None) -> tuple[str, list]:
    where: list[str] = []
    args: list = []
    if source:
        where.append("source = ?")
        args.append(source)
    if account_id:
        where.append("account_id = ?")
        args.append(account_id)
    if currency:
        where.append("currency = ?")
        args.append(currency)
    if since:
        where.append("date >= ?")
        args.append(since)
    if until:
        where.append("date <= ?")
        args.append(until)
    return (f"WHERE {' AND '.join(where)}" if where else ""), args


def list_transactions(conn: sqlite3.Connection, *, source: str | None = None,
                      account_id: str | None = None, currency: str | None = None,
                      since: str | None = None, until: str | None = None,
                      limit: int = 100, offset: int = 0) -> list[Transaction]:
    """Transactions newest-date first (external_id tiebreak), filtered + paginated."""
    clause, args = _txn_filter(source, account_id, currency, since, until)
    rows = conn.execute(
        f"SELECT * FROM transactions {clause} "
        f"ORDER BY date DESC, external_id LIMIT ? OFFSET ?",
        [*args, limit, offset]).fetchall()
    return [_row_to_txn(r) for r in rows]


def count_transactions(conn: sqlite3.Connection, *, source: str | None = None,
                       account_id: str | None = None, currency: str | None = None,
                       since: str | None = None, until: str | None = None) -> int:
    """Total matching rows (for pagination), ignoring limit/offset."""
    clause, args = _txn_filter(source, account_id, currency, since, until)
    return conn.execute(
        f"SELECT COUNT(*) FROM transactions {clause}", args).fetchone()[0]


def list_holdings(conn: sqlite3.Connection, source: str | None = None) -> list[Holding]:
    where: list[str] = []
    args: list = []
    if source:
        where.append("source = ?")
        args.append(source)
    clause = f"WHERE {' AND '.join(where)}" if where else ""
    rows = conn.execute(
        f"SELECT * FROM holdings {clause} ORDER BY source, account_id, symbol",
        args).fetchall()
    return [_row_to_holding(r) for r in rows]


def portfolio_summary(conn: sqlite3.Connection) -> dict:
    """Aggregate view: cash balances by currency, holdings value by currency, and
    per-source counts. Cash and holdings are kept separate (no FX conversion — the
    app decides how to display / convert)."""
    cash: dict[str, float] = {}
    for r in conn.execute(
            "SELECT currency, COALESCE(SUM(balance),0) v FROM accounts "
            "WHERE balance IS NOT NULL GROUP BY currency"):
        cash[r["currency"] or ""] = round(r["v"], 2)
    holdings: dict[str, float] = {}
    for r in conn.execute(
            "SELECT currency, COALESCE(SUM(market_value),0) v FROM holdings "
            "WHERE market_value IS NOT NULL GROUP BY currency"):
        holdings[r["currency"] or ""] = round(r["v"], 2)
    return {
        "cash_by_currency": cash,
        "holdings_value_by_currency": holdings,
        "counts": {
            "accounts": conn.execute("SELECT COUNT(*) FROM accounts").fetchone()[0],
            "transactions": conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0],
            "holdings": conn.execute("SELECT COUNT(*) FROM holdings").fetchone()[0],
        },
    }


def recent_syncs(conn: sqlite3.Connection, source: str | None = None,
                 limit: int = 20) -> list[dict]:
    """Most recent sync_runs rows (optionally for one source), newest first."""
    if source:
        rows = conn.execute(
            "SELECT * FROM sync_runs WHERE source = ? ORDER BY id DESC LIMIT ?",
            (source, limit)).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM sync_runs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


# Error substrings that mean "the credential/session is dead, re-auth needed"
# (vs a transient network/rate-limit blip). Kept small and precise: matched against
# the stored `error` text, which is formatted "{ExceptionType}: {message}".
_AUTH_ERROR_HINTS = ("AuthError", "CerrarSesion", "401", "403",
                     "expired", "Unauthorized", "invalid_token", "login")


def last_run(conn: sqlite3.Connection, source: str) -> dict | None:
    """Most recent sync_runs row for `source` (any status), or None."""
    row = conn.execute(
        "SELECT * FROM sync_runs WHERE source = ? ORDER BY id DESC LIMIT 1",
        (source,)).fetchone()
    return dict(row) if row else None


def connector_status(conn: sqlite3.Connection, now: str,
                     limits: dict[str, int]) -> list[dict]:
    """Per-connector freshness: last OK sync, age, staleness limit, stale flag,
    and a `needs_login` signal when the latest run failed with an auth-type error
    (so a connector whose session/token expired never silently goes dark).
    Driven by `limits` (source -> max age seconds) so it covers every registered
    connector, even ones that have never produced a sync_run."""
    now_dt = datetime.fromisoformat(now)
    out = []
    for source, limit in limits.items():
        last = last_ok_sync(conn, source)
        age = None if last is None else (now_dt - datetime.fromisoformat(last)).total_seconds()
        run = last_run(conn, source)
        last_error = run.get("error") if run else None
        needs_login = bool(
            run and run.get("status") == "error" and last_error
            and any(h.lower() in last_error.lower() for h in _AUTH_ERROR_HINTS)
        )
        out.append({
            "source": source,
            "last_ok_sync": last,
            "age_seconds": age,
            "staleness_limit_seconds": limit,
            "stale": age is None or age > limit,
            "last_status": run.get("status") if run else None,
            "last_error": last_error,
            "needs_login": needs_login,
        })
    return out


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
