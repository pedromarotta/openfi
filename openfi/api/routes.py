"""REST endpoints. Read endpoints are plain `def` (run in the ASGI threadpool, so
the blocking sqlite calls don't stall the event loop); `POST /sync` is too, since
it does blocking network I/O to each provider.

Every data endpoint depends on `require_key`; `/health` is public, and so is the
dashboard page at `/`, which holds no data.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from fastapi import APIRouter, Depends, Query
from fastapi.responses import FileResponse

from openfi.storage import repo

from .. import __version__, service
from .deps import get_conn, get_settings, require_key, require_own_origin
from .schemas import (
    AccountOut,
    ConnectorOut,
    HealthOut,
    HoldingOut,
    Page,
    StatusOut,
    SummaryOut,
    SyncResultOut,
    TransactionOut,
)

router = APIRouter()


@router.get("/", include_in_schema=False)
def dashboard():
    return FileResponse(Path(__file__).with_name("dashboard.html"), media_type="text/html")


@router.get("/health", response_model=HealthOut, tags=["meta"])
def health(settings=Depends(get_settings)):
    from openfi.core.registry import CONNECTORS

    return HealthOut(
        status="ok",
        version=__version__,
        connectors=len(CONNECTORS),
        auth="enabled" if settings.auth_enabled else "open",
    )


@router.get("/connectors", response_model=list[ConnectorOut], tags=["connectors"],
            dependencies=[Depends(require_key)])
def connectors(conn: sqlite3.Connection = Depends(get_conn)):
    return [ConnectorOut(**c) for c in service.list_connectors(conn)]


@router.get("/status", response_model=list[StatusOut], tags=["connectors"],
            dependencies=[Depends(require_key)])
def status(conn: sqlite3.Connection = Depends(get_conn)):
    return [StatusOut(**s) for s in service.status(conn)]


@router.get("/accounts", response_model=list[AccountOut], tags=["data"],
            dependencies=[Depends(require_key)])
def accounts(
    conn: sqlite3.Connection = Depends(get_conn),
    source: str | None = Query(default=None),
    account_type: str | None = Query(default=None),
):
    return [AccountOut.of(a) for a in repo.list_accounts(conn, source, account_type)]


@router.get("/transactions", response_model=Page, tags=["data"],
            dependencies=[Depends(require_key)])
def transactions(
    conn: sqlite3.Connection = Depends(get_conn),
    source: str | None = Query(default=None),
    account_id: str | None = Query(default=None),
    currency: str | None = Query(default=None),
    since: str | None = Query(default=None, description="ISO date lower bound (>=)"),
    until: str | None = Query(default=None, description="ISO date upper bound (<=)"),
    limit: int = Query(default=100, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
):
    kw = dict(source=source, account_id=account_id, currency=currency,
              since=since, until=until)
    items = repo.list_transactions(conn, limit=limit, offset=offset, **kw)
    total = repo.count_transactions(conn, **kw)
    return Page(items=[TransactionOut.of(t) for t in items],
                total=total, limit=limit, offset=offset)


@router.get("/holdings", response_model=list[HoldingOut], tags=["data"],
            dependencies=[Depends(require_key)])
def holdings(
    conn: sqlite3.Connection = Depends(get_conn),
    source: str | None = Query(default=None),
):
    return [HoldingOut.of(h) for h in repo.list_holdings(conn, source)]


@router.get("/summary", response_model=SummaryOut, tags=["data"],
            dependencies=[Depends(require_key)])
def summary(conn: sqlite3.Connection = Depends(get_conn)):
    return SummaryOut(**repo.portfolio_summary(conn))


@router.get("/syncs", tags=["sync"], dependencies=[Depends(require_key)])
def syncs(
    conn: sqlite3.Connection = Depends(get_conn),
    source: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=200),
):
    return repo.recent_syncs(conn, source, limit)


@router.post("/sync", response_model=list[SyncResultOut], tags=["sync"],
             dependencies=[Depends(require_key), Depends(require_own_origin)])
def sync(
    conn: sqlite3.Connection = Depends(get_conn),
    connector: list[str] | None = Query(
        default=None, description="Connector name(s) to sync; omit for all enabled."),
):
    results = service.run_sync(conn, only=connector or None)
    return [SyncResultOut(source=r.source, status=r.status, counts=r.counts,
                          n_inserted=r.n_inserted, error=r.error) for r in results]
