"""Round-trip: Galicia fixtures -> parse -> orchestrator.persist -> SQLite.

Proves the Phase 0 foundation wires together end-to-end (no network): the
existing galicia parsers feed the normalization + storage path, dedupe works,
and Galicia movements (no comprobante) get a stable hashed external_id.
"""

from pathlib import Path

from open_finance_arg.connectors.galicia import operations as gops
from open_finance_arg.core.session import Response
from open_finance_arg.storage import db
from open_finance_arg.sync import orchestrator

FIXTURES = Path(__file__).parent / "fixtures"


def _resp(name: str) -> Response:
    return Response(200, {}, (FIXTURES / name).read_text(encoding="utf-8"), "x")


def test_galicia_fixtures_roundtrip_into_sqlite():
    conn = db.connect(":memory:")
    accounts = gops.SECCION_MIS_CUENTAS.parse(_resp("get_seccion_mis_cuentas.json"))
    movements = gops.MOVIMIENTOS_CUENTA.parse(_resp("get_movimientos_cuenta.json"))

    counts, inserted = orchestrator.persist(conn, "galicia", [accounts, movements])

    assert counts["accounts"] == 2
    assert counts["transactions"] == 2
    assert len(inserted) == 2

    # stored + stamped with source and a normalized ISO date
    assert conn.execute("SELECT COUNT(*) FROM accounts WHERE source='galicia'").fetchone()[0] == 2
    rows = conn.execute("SELECT source, date, external_id FROM transactions").fetchall()
    assert all(r["source"] == "galicia" for r in rows)
    assert all(r["date"].startswith("2026-") and r["date"][4] == "-" for r in rows)  # yyyy-mm-dd
    assert all(r["external_id"] for r in rows)  # hashed (Galicia voucher is None)


def test_persist_is_idempotent():
    conn = db.connect(":memory:")
    movements = gops.MOVIMIENTOS_CUENTA.parse(_resp("get_movimientos_cuenta.json"))
    accounts = gops.SECCION_MIS_CUENTAS.parse(_resp("get_seccion_mis_cuentas.json"))

    orchestrator.persist(conn, "galicia", [accounts, movements])
    counts2, inserted2 = orchestrator.persist(conn, "galicia", [accounts, movements])

    assert inserted2 == []                      # stable hashed external_id dedupes
    assert counts2["transactions"] == 0
    assert conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0] == 2
