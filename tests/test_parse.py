"""Parse + build tests for the post-login data operations.

These run fully offline against the redacted fixtures — no network, no creds.
When you drop a real (redacted) response into tests/fixtures via
tools/redact_response.py, these tests lock the parser's contract to it.

    pytest -q
"""

from pathlib import Path

import pytest

from openfi.core import guard
from openfi.core.errors import WriteGuardError
from openfi.core.models import Account, MovementsPage
from openfi.core.session import Response
from openfi.connectors.galicia.config import Settings
from openfi.connectors.galicia import operations as ops

FIXTURES = Path(__file__).parent / "fixtures"


def fixture(name: str) -> Response:
    """Load a fixture JSON into a normalized Response, as the session would yield."""
    text = (FIXTURES / name).read_text(encoding="utf-8")
    return Response(status_code=200, headers={}, text=text, url="https://test.local")


def settings(**over) -> Settings:
    base = dict(
        dni="12345678", usuario="myuser", clave="secret",
        backend="curl_cffi", impersonate="chrome",
        base_url="https://onlinebanking.bancogalicia.com.ar",
        cuentas_url="https://cuentas.bancogalicia.com.ar",
        read_only=True, proxy=None,
    )
    base.update(over)
    return Settings(**base)


# --------------------------------------------------------------------------
# build_request
# --------------------------------------------------------------------------
def test_build_seccion_mis_cuentas():
    spec = ops.SECCION_MIS_CUENTAS.build({}, settings())
    assert spec.method == "POST"
    assert spec.path == "/Dashboard/GetSeccionMisCuentas"
    assert spec.headers["X-Requested-With"] == "XMLHttpRequest"
    assert spec.json is None and spec.data is None      # no body, like the capture


def test_build_movimientos_cuenta_hits_cuentas_host_with_form_body():
    spec = ops.MOVIMIENTOS_CUENTA.build(
        {"fd": "04/12/2025", "fh": "05/06/2026"}, settings()
    )
    assert spec.method == "POST"
    # absolute URL on the cuentas host, not the onlinebanking base
    assert spec.path == "https://cuentas.bancogalicia.com.ar/Cuentas/GetMovimientosCuenta"
    assert spec.data == {
        "fd": "04/12/2025", "fh": "05/06/2026", "motivo": "Todos", "pagina": 0,
    }
    assert "x-www-form-urlencoded" in spec.headers["Content-Type"]


def test_build_movimientos_requires_date_range():
    with pytest.raises(ValueError):
        ops.MOVIMIENTOS_CUENTA.build({"fd": "04/12/2025"}, settings())


# --------------------------------------------------------------------------
# parse_response
# --------------------------------------------------------------------------
def test_parse_seccion_mis_cuentas():
    accounts = ops.SECCION_MIS_CUENTAS.parse(fixture("get_seccion_mis_cuentas.json"))
    assert len(accounts) == 2

    usd = accounts[0]
    assert isinstance(usd, Account)
    assert usd.currency == "USD"
    assert usd.kind == "Caja Ahorro dólares"
    assert usd.number == "000000000001"          # spaces stripped from aria-label
    assert usd.balance == pytest.approx(1200.50)  # es-AR "1.200,50"
    # selection metadata for movements: LinkToMovimientos(2, 'USD')
    assert usd.select_index == 2
    assert usd.select_code == "USD"

    ars = accounts[1]
    assert ars.currency == "ARS"
    assert ars.kind == "Cuenta Corriente pesos"
    assert ars.balance == pytest.approx(152340.55)
    assert ars.select_index == 0
    assert ars.select_code == "CC"


def test_parse_seccion_raises_on_iserror():
    from openfi.core.errors import ConnectorError as GaliciaError
    body = Response(status_code=200, headers={}, text='{"IsError":true,"Model":null}', url="x")
    with pytest.raises(GaliciaError):
        ops.SECCION_MIS_CUENTAS.parse(body)


def test_parse_movimientos_cuenta():
    page = ops.MOVIMIENTOS_CUENTA.parse(fixture("get_movimientos_cuenta.json"))
    assert isinstance(page, MovementsPage)
    assert page.page == 0
    assert page.has_more is False          # CantidadMovimientosRestantes == 0
    assert len(page.transactions) == 2

    debit, credit = page.transactions
    # debit: ImporteCredito "0,00" + ImporteDebito "-1.101,00" -> -1101.00
    assert debit.amount == pytest.approx(-1101.00)
    assert debit.currency == "USD"         # derived from "U$D" label
    assert debit.date == "29/05/2026"
    assert debit.description == "Transferencia a terceros"
    assert debit.balance_after == pytest.approx(0.0)
    # credit: "1.100,00" + "0,00" -> +1100.00
    assert credit.amount == pytest.approx(1100.00)
    assert credit.balance_after == pytest.approx(1101.0)
    assert credit.currency == "USD"


def test_parse_movimientos_cerrarsesion():
    body = Response(status_code=200, headers={},
                    text='{"IsError":true,"Model":{"CerrarSesion":true}}', url="x")
    from openfi.core.errors import AuthError
    with pytest.raises(AuthError):
        ops.MOVIMIENTOS_CUENTA.parse(body)


@pytest.mark.parametrize("op", [ops.SECCION_MIS_CUENTAS, ops.MOVIMIENTOS_CUENTA])
@pytest.mark.parametrize("text", ["<html><form id='login'></form></html>", "{}", "[]",
                                  '{"IsError":false,"Model":null}'])
def test_parse_without_data_is_an_error_not_an_empty_result(op, text):
    from openfi.core.errors import AuthError
    with pytest.raises(AuthError, match="no data"):
        op.parse(Response(status_code=200, headers={}, text=text, url="x"))


def test_parse_raises_on_expired_session():
    from openfi.core.errors import AuthError
    expired = Response(status_code=302, headers={}, text="", url="x")
    # 302 here means redirected to login (not ok) -> treated as auth failure
    with pytest.raises(AuthError):
        ops.SECCION_MIS_CUENTAS.parse(expired)


# --------------------------------------------------------------------------
# read-only guard: these data calls are POST-but-read; mutating stays blocked
# --------------------------------------------------------------------------
def test_guard_allows_declared_read_post():
    guard.check("POST", "/Dashboard/GetSeccionMisCuentas", read_only=True, read_post_ok=True)
    guard.check("POST", "/Cuentas/GetMovimientosCuenta", read_only=True, read_post_ok=True)


def test_guard_blocks_read_post_when_not_declared():
    with pytest.raises(WriteGuardError):
        guard.check("POST", "/Cuentas/GetMovimientosCuenta", read_only=True, read_post_ok=False)


def test_guard_always_blocks_mutating_even_if_read_post_ok():
    with pytest.raises(WriteGuardError):
        guard.check("POST", "/Transferencias/Enviar", read_only=True, read_post_ok=True)


def test_guard_allows_ibkr_flex_sendrequest_despite_send_substring():
    # IBKR's Flex Web Service "SendRequest" is a read-only GET; the "send" hint
    # must not block it. The statement-fetch GET (same path root) is fine too.
    guard.check("GET", "/AccountManagement/FlexWebService/SendRequest", read_only=True)
    guard.check("GET", "/AccountManagement/FlexWebService/GetStatement", read_only=True)


def test_guard_still_blocks_real_send_paths():
    # The exemption is narrow: a genuine money-send path is still refused.
    with pytest.raises(WriteGuardError):
        guard.check("POST", "/api/sendMoney", read_only=True, read_post_ok=True)
