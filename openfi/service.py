"""Service layer: the connector-agnostic operations the API *and* CLI call.

This is the shared seam a future MCP server would sit on too — it owns nothing
HTTP-specific. Each function takes an open connection (so the API can manage
per-request connections and tests can pass an in-memory DB) except the sync
triggers, which orchestrate a full run.
"""

from __future__ import annotations

import sqlite3

from openfi.core.registry import enabled_connectors, staleness_limits
from openfi.storage import db, repo
from openfi.sync import sync_all
from openfi.sync.orchestrator import SyncResult

from .bootstrap import load_connectors


def open_db(db_path: str | None = None) -> sqlite3.Connection:
    """Open (and migrate) the store. `db_path` overrides the default location."""
    return db.connect(db_path) if db_path else db.connect()


# --- Discovery / freshness -------------------------------------------------
def list_connectors(conn: sqlite3.Connection) -> list[dict]:
    """Every enabled connector with cadence + freshness (the `openfi list` view)."""
    now = db.now_iso()
    limits = staleness_limits()
    status = {s["source"]: s for s in repo.connector_status(conn, now, limits)}
    out = []
    for name, spec in enabled_connectors().items():
        st = status.get(name, {})
        out.append({
            "name": name,
            "cadence": spec.cadence,
            "staleness_limit_seconds": spec.staleness_seconds(),
            "last_ok_sync": st.get("last_ok_sync"),
            "age_seconds": st.get("age_seconds"),
            "stale": st.get("stale", True),
            "needs_login": st.get("needs_login", False),
            "last_error": st.get("last_error"),
        })
    return out


def status(conn: sqlite3.Connection) -> list[dict]:
    """Full connector-status rows for every registered connector."""
    return repo.connector_status(conn, db.now_iso(), staleness_limits())


# --- Sync ------------------------------------------------------------------
def run_sync(conn: sqlite3.Connection, only: list[str] | None = None) -> list[SyncResult]:
    """Run enabled connectors (optionally a subset) and persist. Blocking —
    callers on an event loop should dispatch this to a thread."""
    return sync_all(conn, only=only)


# --- Bootstrap -------------------------------------------------------------
def ensure_connectors_loaded() -> list[str]:
    """Idempotently import bundled connectors + installed plugins."""
    return load_connectors()
