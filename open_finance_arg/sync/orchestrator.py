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
from dataclasses import dataclass, field
from typing import Any, Callable

from open_finance_arg.core.models import Account, Holding, MovementsPage, Transaction
from open_finance_arg.core.operations import run
from open_finance_arg.core.registry import ConnectorSpec, enabled_connectors, staleness_limits
from open_finance_arg.core.session import Response
from open_finance_arg.storage import db, repo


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


def _dedupe_key(t: Transaction, source: str) -> str:
    """Stable per-source id for a transaction. Prefer an explicit id, else the
    voucher, else a hash of the salient fields (Galicia movements have no
    comprobante, so they fall back to the hash)."""
    if t.external_id:
        return t.external_id
    if t.voucher:
        return t.voucher
    basis = f"{source}|{t.date}|{t.amount}|{t.description}|{t.balance_after}"
    return hashlib.sha1(basis.encode("utf-8")).hexdigest()


def _collect(models: Any, into: tuple[list, list, list]) -> None:
    """Flatten an op's return value into (accounts, txns, holdings) lists."""
    accounts, txns, holdings = into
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
    # other types (AuthState, etc.) are ignored


def persist(conn, source: str, model_batches: list[Any],
            now: str | None = None) -> tuple[dict, list[Transaction]]:
    """Classify, stamp (source/external_id/normalized date), and upsert.

    Returns (counts, inserted_transactions). Idempotent: re-persisting the same
    data inserts no new transactions.
    """
    now = now or db.now_iso()
    accounts: list[Account] = []
    txns: list[Transaction] = []
    holdings: list[Holding] = []
    for batch in model_batches:
        _collect(batch, (accounts, txns, holdings))

    for a in accounts:
        if not a.source:
            a.source = source
    for h in holdings:
        if not h.source:
            h.source = source
    for t in txns:
        if not t.source:
            t.source = source
        t.external_id = _dedupe_key(t, source)
        t.date = _norm_date(t.date)

    n_acc = repo.upsert_accounts(conn, accounts, now)
    inserted = repo.upsert_transactions(conn, txns, now)
    # Holdings are a snapshot: when a batch carries any, treat it as the complete
    # current set and replace the source's rows (so sold-out positions disappear).
    # A batch with no holdings (e.g. a transactions-only backfill) leaves them be.
    n_hold = repo.replace_holdings(conn, source, holdings, now) if holdings else 0
    counts = {"accounts": n_acc, "transactions": len(inserted), "holdings": n_hold}
    return counts, inserted


# ---------------------------------------------------------------------------
# Sync
# ---------------------------------------------------------------------------
def sync_one(conn, spec: ConnectorSpec, params_by_op: dict | None = None,
             now: str | None = None,
             on_new: Callable[[str, list[Transaction]], None] | None = None) -> SyncResult:
    """Run one connector's read-only operations and persist. Resilient: never
    raises — failures are captured into the returned SyncResult and sync_runs."""
    started = now or db.now_iso()
    params_by_op = params_by_op or {}
    session = None
    counts: dict = {}
    inserted: list[Transaction] = []
    status, error = "ok", None
    try:
        settings = spec.load_settings()
        batches: list[Any] = []
        for op in spec.registry.values():
            if not getattr(op, "read_only", True):
                continue
            params = params_by_op.get(op.name)
            driver = getattr(op, "driver", None)
            if getattr(op, "transport", "curl") == "browser":
                if not spec.browser_runner:
                    raise RuntimeError(f"{spec.name}.{op.name} is browser-transport "
                                       f"but no browser_runner is registered")
                raw = spec.browser_runner(settings, op, params)
                batches.append(op.parse(Response(200, {}, raw, "browser://")))
            elif driver is not None:
                # Multi-step API driver (e.g. MP report: create -> poll -> download).
                if session is None:
                    session = spec.build_session(settings)
                    if session is None:
                        raise RuntimeError(f"{spec.name}: build_session returned None")
                raw = driver(session, settings, params)
                batches.append(op.parse(Response(200, {}, raw, "driver://")))
            else:
                if session is None:
                    session = spec.build_session(settings)
                    if session is None:
                        raise RuntimeError(f"{spec.name}: build_session returned None "
                                           f"(no authenticated session available)")
                batches.append(run(session, op, params))
        counts, inserted = persist(conn, spec.name, batches, started)
    except Exception as e:  # isolate per connector
        status, error = "error", f"{type(e).__name__}: {e}"
    finally:
        if session is not None:
            try:
                session.close()
            except Exception:
                pass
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
