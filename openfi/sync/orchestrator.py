"""sync_all / sync_one + the staleness heartbeat.

Each connector runs in its own try/except so one failing never aborts the
others; every run is recorded in `sync_runs` (status ok|error). Normalization +
persistence is factored into `persist()` so the whole round-trip is unit-testable
against fixtures without any network.

Freshness is a first-class concern: `check_staleness()` is a SEPARATE sweep over
ALL connectors (not logic inside a connector's run) — a connector that silently
stops succeeding executes nothing to alarm itself, so an external sweep must
notice its *absence* of OK syncs.
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Callable

from openfi.core.errors import AuthError
from openfi.core.models import (
    Account,
    Holding,
    HoldingsSnapshot,
    MovementsPage,
    Transaction,
)
from openfi.core.operations import run
from openfi.core.registry import ConnectorSpec, enabled_connectors, staleness_limits
from openfi.core.session import Response
from openfi.storage import db, repo


@dataclass
class SyncResult:
    source: str
    status: str                       # "ok" | "error"
    counts: dict = field(default_factory=dict)
    n_inserted: int = 0
    error: str | None = None


# ---------------------------------------------------------------------------
# Normalization helpers
# ---------------------------------------------------------------------------
_DDMMYYYY = re.compile(r"^(\d{2})/(\d{2})/(\d{4})$")


def _norm_date(s: str) -> str:
    """dd/mm/yyyy -> yyyy-mm-dd; pass through anything else unchanged."""
    m = _DDMMYYYY.match(s or "")
    return f"{m.group(3)}-{m.group(2)}-{m.group(1)}" if m else (s or "")


def _dedupe_key(conn, t: Transaction, source: str, seen: Counter) -> str:
    """Stable per-source id for a transaction. Prefer an explicit id, else the
    voucher, else a hash of the salient fields (Galicia movements have no
    comprobante, so they fall back to the hash).

    `seen` counts the hashed rows of one operation result, so two identical
    movements in it get different ids.

    shortcut: identical rows are only told apart within one result; if the first is
    gone from the next result, the second counts as the one already stored. Needs an
    id from the provider to do better."""
    if t.external_id:
        return t.external_id
    if t.voucher:
        return t.voucher
    basis = f"{source}|{t.date}|{t.amount}|{t.description}|{t.balance_after}"
    old_key = _sha1(basis)
    if t.account_id:
        basis += f"|{t.account_id}"
    seen[basis] += 1
    if seen[basis] > 1:
        return _sha1(f"{basis}|#{seen[basis]}")
    # Databases from before account_id was hashed have this row under the old key.
    if t.account_id and conn.execute(
            "SELECT 1 FROM transactions WHERE source = ? AND external_id = ? AND account_id = ?",
            (t.source, old_key, t.account_id)).fetchone():
        return old_key
    return _sha1(basis)


def _sha1(s: str) -> str:
    return hashlib.sha1(s.encode("utf-8")).hexdigest()


def _collect(models: Any, into: tuple[list, list, list, list]) -> None:
    """Flatten an op's return value into (accounts, txns, holdings, snapshots) lists."""
    accounts, txns, holdings, snapshots = into
    if models is None:
        return
    if isinstance(models, MovementsPage):
        txns.extend(models.transactions)
    elif isinstance(models, (list, tuple)):
        for m in models:
            _collect(m, into)
    elif isinstance(models, Account):
        accounts.append(models)
    elif isinstance(models, Transaction):
        txns.append(models)
    elif isinstance(models, Holding):
        holdings.append(models)
    elif isinstance(models, HoldingsSnapshot):
        snapshots.append(models)
        holdings.extend(models.holdings)
    # other types (AuthState, etc.) are ignored


def persist(conn, source: str, model_batches: list[Any],
            now: str | None = None, *, partial: bool = False) -> tuple[dict, list[Transaction]]:
    """Classify, stamp (source/external_id/normalized date), and upsert, all in one
    transaction: if anything fails, nothing is saved.

    `model_batches` has one entry per operation result. `partial` says that some
    operation failed, so a bare list of Holding may not be the complete set.

    Returns (counts, inserted_transactions). Idempotent: re-persisting the same
    data inserts no new transactions.
    """
    now = now or db.now_iso()
    accounts: list[Account] = []
    txns: list[Transaction] = []
    holdings: list[Holding] = []
    snapshots: list[HoldingsSnapshot] = []
    for batch in model_batches:
        batch_txns: list[Transaction] = []
        _collect(batch, (accounts, batch_txns, holdings, snapshots))
        seen: Counter = Counter()
        for t in batch_txns:
            if not t.source:
                t.source = source
            t.external_id = _dedupe_key(conn, t, source, seen)
            t.date = _norm_date(t.date)
        txns.extend(batch_txns)

    for a in accounts:
        if not a.source:
            a.source = source
    for h in holdings:
        if not h.source:
            h.source = source

    with conn:
        n_acc = repo.upsert_accounts(conn, accounts, now)
        inserted = repo.upsert_transactions(conn, txns, now)
        # Holdings are a snapshot: when a batch carries any, treat it as the complete
        # current set and replace the source's rows (so sold-out positions disappear).
        # A batch with no holdings (e.g. a transactions-only backfill) leaves them be,
        # unless it says so with an empty HoldingsSnapshot.
        if snapshots or (holdings and not partial):
            n_hold = repo.replace_holdings(conn, source, holdings, now)
        else:
            n_hold = repo.upsert_holdings(conn, holdings, now)
    counts = {"accounts": n_acc, "transactions": len(inserted), "holdings": n_hold}
    return counts, inserted


# ---------------------------------------------------------------------------
# Sync
# ---------------------------------------------------------------------------
def sync_one(conn, spec: ConnectorSpec, params_by_op: dict | None = None,
             now: str | None = None,
             on_new: Callable[[str, list[Transaction]], None] | None = None) -> SyncResult:
    """Run one connector's read-only operations and persist. Resilient: never
    raises — failures are captured into the returned SyncResult and sync_runs. One
    failing operation doesn't stop the others: what they return is still saved, and
    the run is recorded as an error."""
    started = now or db.now_iso()
    params_by_op = params_by_op or {}
    session = None
    session_error: Exception | None = None
    counts: dict = {}
    inserted: list[Transaction] = []
    errors: list[str] = []

    def open_session():
        """Built once per sync. A failed login is not retried by the next operation,
        browser ones included: repeated bad logins can lock a bank account."""
        nonlocal session, session_error
        if session is not None:
            return session
        if session_error is not None:
            raise session_error
        try:
            session = spec.build_session(settings)
            if session is None:
                raise RuntimeError(f"{spec.name}: build_session returned None "
                                   f"(no authenticated session available)")
        except Exception as e:
            session_error = e
            raise
        return session

    try:
        settings = spec.load_settings()
        batches: list[Any] = []
        for op in spec.registry.values():
            if not getattr(op, "read_only", True):
                continue
            params = params_by_op.get(op.name)
            driver = getattr(op, "driver", None)
            try:
                if getattr(op, "transport", "curl") == "browser":
                    if not spec.browser_runner:
                        raise RuntimeError(f"{spec.name}.{op.name} is browser-transport "
                                           f"but no browser_runner is registered")
                    if session_error is not None:
                        raise session_error
                    try:
                        raw = spec.browser_runner(settings, op, params)
                    except AuthError as e:      # the runner logs in by itself
                        session_error = e
                        raise
                    batches.append(op.parse(Response(200, {}, raw, "browser://")))
                elif driver is not None:
                    # Multi-step API driver (e.g. MP report: create -> poll -> download).
                    raw = driver(open_session(), settings, params)
                    batches.append(op.parse(Response(200, {}, raw, "driver://")))
                else:
                    batches.append(run(open_session(), op, params))
            except Exception as e:  # isolate per operation
                errors.append(f"{type(e).__name__}: {e}")
        counts, inserted = persist(conn, spec.name, batches, started, partial=bool(errors))
    except Exception as e:  # isolate per connector
        errors.append(f"{type(e).__name__}: {e}")
    finally:
        if session is not None:
            try:
                session.close()
            except Exception:
                pass
    status = "error" if errors else "ok"
    error = "; ".join(dict.fromkeys(errors)) or None     # same failure in two ops: say it once
    repo.record_sync(conn, spec.name, started, db.now_iso(), status, counts, error)
    if on_new and inserted:
        on_new(spec.name, inserted)
    return SyncResult(spec.name, status, counts, len(inserted), error)


def sync_all(conn, only: list[str] | None = None, now: str | None = None,
             on_new: Callable[[str, list[Transaction]], None] | None = None) -> list[SyncResult]:
    """Run every enabled connector (optionally filtered by `only`)."""
    results = []
    for name, spec in enabled_connectors().items():
        if only and name not in only:
            continue
        results.append(sync_one(conn, spec, now=now, on_new=on_new))
    return results


def check_staleness(conn, now: str | None = None):
    """Heartbeat sweep: connectors whose time since last OK sync exceeds their
    staleness limit (or that never synced OK). Returns repo.stale_connectors rows.
    """
    now = now or db.now_iso()
    return repo.stale_connectors(conn, now, staleness_limits())
