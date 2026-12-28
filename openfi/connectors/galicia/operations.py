"""Operations = (build_request, parse_response) pairs.

This is the layer you fill in from your captured network traffic. The shape is
deliberately MCP-friendly:

    operation := Operation(name, description, build, parse)
    build(params, settings) -> RequestSpec      # pure: no I/O
    parse(response)         -> typed model       # pure: no I/O

A future MCP server just iterates REGISTRY, exposes each Operation as a tool,
and routes a tool call through run(). Because build/parse are pure, they're
trivially unit-testable against a saved response from captures/.

Everything below the LOGIN/ACCOUNTS/TRANSACTIONS markers is a stub. Replace the
RequestSpec fields and parse bodies with what you actually see in the network
tab — the surrounding plumbing (auth, guard, backend) already works.
"""

from __future__ import annotations

import re
from typing import Any

from openfi.core.operations import (  # shared machinery + generic helpers
    Operation,
    RequestSpec,
    _ccy_from_label,
    _num,
    _safe_json,
    fetch_raw,  # noqa: F401  (re-exported for scripts/explore.py)
    run,
)

from openfi.core.errors import AuthError, ConnectorError as GaliciaError
from openfi.core.models import Account, AuthState, MovementsPage, Transaction
from openfi.core.session import Response, Session

from .config import Settings


# ===========================================================================
# LOGIN  — replace with the real auth exchange from your capture.
# ===========================================================================
# Galicia's login is typically a multi-step exchange (e.g. POST credentials ->
# receive a token / set cookies -> possibly an OTP step). Model each HTTP step
# as its own Operation if needed, or chain them in a small login() helper like
# the one below.

def _build_login(params: dict[str, Any], s: Settings) -> RequestSpec:
    """Real Galicia login: POST /Users/LogIn (application/x-www-form-urlencoded).

    Captured field mapping:
        DocumentNumber           <- DNI       (plaintext)
        UserName                 <- usuario   (was zeroed in the capture)
        EncriptedPassword        <- clave, but RSA+AES hybrid-encrypted in
                                    login.js (rsa.setPublicKey(m,e); rsa.encrypt).
                                    The plaintext `Password` field is a 0000 decoy.
        __RequestVerificationToken  CSRF token scraped from the GET /login page.
        DevicePrintAdaptive      device fingerprint blob built by client JS.

    Because the clave is encrypted client-side with a per-session key, we can't
    build a valid body from the plaintext clave alone. Two ways to satisfy this:

      (A) Replicate the JS: GET /login -> scrape __RequestVerificationToken +
          fetch the RSA modulus/exponent from sifo .../requestserver, run the
          hybrid encrypt, synthesize DevicePrintAdaptive. Pass the results in via
          params['verification_token'] and params['encripted_password'].
      (B) Easier: skip this and use the Playwright fallback to log in in a real
          browser, then replay the read-only data calls over the fast session.

    This builder takes the precomputed pieces via params so it stays pure/no-I/O;
    the orchestration that produces them lives in login() / the fallback.
    """
    s.require("dni", "usuario", "base_url")
    token = params.get("verification_token")
    enc = params.get("encripted_password")
    if not token or not enc:
        raise AuthError(
            "Direct login needs the per-session __RequestVerificationToken and the "
            "client-side-encrypted clave (EncriptedPassword). Provide them via "
            "params['verification_token'] / params['encripted_password'], or use "
            "galicia.fallback.playwright_login (recommended)."
        )
    return RequestSpec(
        method="POST",
        path="/Users/LogIn",
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Origin": s.base_url,
            "Referer": f"{s.base_url}/login",
        },
        data={
            "__RequestVerificationToken": token,
            "EncriptedPassword": enc,
            "DocumentNumber": s.dni,
            "UserName": s.usuario,
            "Password": "0000",                         # decoy, matches the capture
            "RememberMe": "false",
            "DevicePrintAdaptive": params.get("device_print", ""),
            "isDebugEnabled": "false",
            "CodigoProducto": "",
        },
    )


def _parse_login(resp: Response) -> AuthState:
    # A successful Galicia login is a 302 redirect to the dashboard; the auth
    # lives in the session cookies, not a JSON token.
    if resp.status_code in (401, 403):
        raise AuthError(f"Login rejected ({resp.status_code}). Check DNI/usuario/clave or MFA.")
    if resp.status_code not in (200, 302):
        raise AuthError(f"Unexpected login status {resp.status_code}: {resp.text[:300]}")
    return AuthState(access_token=None, extra={"status": resp.status_code})


LOGIN = Operation(
    name="login",
    description="Authenticate and establish a session (cookies/token).",
    build=_build_login,
    parse=_parse_login,
    read_only=True,  # the guard lets a POST to /LogIn through
)


def login(session: Session) -> AuthState:
    """Direct-replay login — NOT the chosen path.

    Kept only to document the exact /Users/LogIn field mapping. The project logs
    in via galicia.fallback.playwright_login instead (real browser does the
    client-side encryption + MFA), so you normally never call this. It raises
    unless you supply the pre-encrypted clave + CSRF token yourself.
    """
    return run(session, LOGIN)


# Headers Galicia's front-end sends on its XHR data calls. Cookie auth only —
# no CSRF token on these reads (confirmed from the HAR).
_AJAX_HEADERS = {
    "Accept": "application/json, text/javascript, */*; q=0.01",
    "X-Requested-With": "XMLHttpRequest",
}


# ===========================================================================
# GetSeccionMisCuentas — dashboard "Mis Cuentas" section (accounts + balances).
# POST /Dashboard/GetSeccionMisCuentas on the onlinebanking host, no body.
# ===========================================================================
# Verified against a real response: the endpoint returns
#   {"IsError": false, "Model": {"CantidadCuentas": N, "Html": "<rendered partial>"}}
# i.e. the accounts are rendered as HTML, not structured JSON. Each account is a
# div.sm-box carrying onclick="LinkToMovimientos(index, 'code')" and an
# aria-label="Acceso a <type> número <d d d ...> saldo <amount>". We parse those.
_BOX_RE = re.compile(r'<div class="sm-box".*?</div>', re.S)
_ONCLICK_RE = re.compile(r"LinkToMovimientos\(\s*(\d+)\s*,\s*&#39;([^&]+)&#39;\s*\)")
_ARIA_RE = re.compile(
    r'aria-label="Acceso a (?P<tipo>.+?) número (?P<num>[\d\s]+?) saldo (?P<saldo>[-\d.,]+)"'
)


def _currency_of(tipo: str, code: str) -> str:
    t = tipo.lower()
    if "dólar" in t or "dolar" in t or code.upper() == "USD":
        return "USD"
    if "peso" in t:
        return "ARS"
    return ""


def _build_seccion_mis_cuentas(params: dict[str, Any], s: Settings) -> RequestSpec:
    s.require("base_url")
    return RequestSpec(
        method="POST",
        path="/Dashboard/GetSeccionMisCuentas",
        headers={
            **_AJAX_HEADERS,
            "Origin": s.base_url,
            "Referer": f"{s.base_url}/inicio",
        },
    )


def _model(data: dict[str, Any], endpoint: str) -> dict[str, Any]:
    """The payload. Without one (e.g. a login page instead of JSON) we read nothing,
    which is not the same as having no accounts or movements."""
    model = data.get("Model")
    if not model:
        raise AuthError(f"{endpoint}: no data in the response; session may be expired.")
    return model


def _parse_seccion_mis_cuentas(resp: Response) -> list[Account]:
    if not resp.ok:
        raise AuthError(
            f"GetSeccionMisCuentas -> {resp.status_code}; session may be expired."
        )
    data = _safe_json(resp) or {}
    if data.get("IsError"):
        raise GaliciaError(f"GetSeccionMisCuentas returned IsError: {data}")
    markup = _model(data, "GetSeccionMisCuentas").get("Html", "")
    out: list[Account] = []
    for box in _BOX_RE.findall(markup):
        aria = _ARIA_RE.search(box)
        if not aria:
            continue
        click = _ONCLICK_RE.search(box)
        idx = int(click.group(1)) if click else None
        code = click.group(2) if click else None
        tipo = aria.group("tipo").strip()
        number = re.sub(r"\s+", "", aria.group("num"))
        out.append(Account(
            id=number,
            kind=tipo,
            currency=_currency_of(tipo, code or ""),
            number=number,
            balance=_num(aria.group("saldo")),
            select_index=idx,
            select_code=code,
            raw={"aria_label": aria.group(0), "onclick_index": idx, "onclick_code": code},
        ))
    return out


SECCION_MIS_CUENTAS = Operation(
    name="get_seccion_mis_cuentas",
    description="Dashboard 'Mis Cuentas' section: accounts, currency and balances.",
    build=_build_seccion_mis_cuentas,
    parse=_parse_seccion_mis_cuentas,
    read_post=True,
)


# ===========================================================================
# GetMovimientosCuenta — movements for the SSO-selected account.
# POST /Cuentas/GetMovimientosCuenta on the cuentas host (form-urlencoded).
# Body (verified from HAR): fd=dd/mm/yyyy & fh=dd/mm/yyyy & motivo=Todos & pagina=0
# The account itself is implicit — set by the SSO profile selection, not the body.
# ===========================================================================
# Response body also not in the HAR -> inferred field names + synthetic fixture.
def _build_movimientos_cuenta(params: dict[str, Any], s: Settings) -> RequestSpec:
    fd = params.get("fd")       # fecha desde, dd/mm/yyyy
    fh = params.get("fh")       # fecha hasta, dd/mm/yyyy
    if not fd or not fh:
        raise ValueError(
            "GetMovimientosCuenta requires params['fd'] and params['fh'] "
            "(dd/mm/yyyy). scripts/explore.py fills a default range for you."
        )
    return RequestSpec(
        method="POST",
        path=f"{s.cuentas_url}/Cuentas/GetMovimientosCuenta",   # absolute: different host
        headers={
            **_AJAX_HEADERS,
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "Origin": s.cuentas_url,
            "Referer": f"{s.cuentas_url}/cuentas/mis-cuentas",
        },
        data={
            "fd": fd,
            "fh": fh,
            "motivo": params.get("motivo", "Todos"),
            "pagina": params.get("pagina", 0),
        },
    )


def _parse_movimientos_cuenta(resp: Response) -> MovementsPage:
    if not resp.ok:
        raise AuthError(
            f"GetMovimientosCuenta -> {resp.status_code}; session may be expired."
        )
    data = _safe_json(resp) or {}
    # Observed when no account is selected on the cuentas host: the API returns
    # {"IsError":true,"Model":{...,"CerrarSesion":true}} and (if hit again) closes
    # the session. Movements require the SSO + profile-selection chain to run in a
    # real browser first (LinkToMovimientos -> SSOEntryPoint -> /cuentas/Perfil...).
    if data.get("IsError"):
        model = data.get("Model") or {}
        if model.get("CerrarSesion"):
            raise AuthError(
                "GetMovimientosCuenta: cuentas session not established / closed "
                "(CerrarSesion). Select the account in-browser first — see "
                "galicia.fallback (account selection is a stateful SSO step)."
            )
        raise GaliciaError(f"GetMovimientosCuenta returned IsError: {data}")
    # Verified real shape: {"IsError":false,"Model":{"Movimientos":[...],
    # "MovimientosPendientes":[...],"NumeroPagina":N,"TotalPaginas":N,
    # "CantidadMovimientosRestantes":N}}. Each movement carries split
    # credit/debit es-AR amount strings (debit pre-signed) and currency only in
    # the *Label fields ("U$D..." vs "$...").
    model = _model(data, "GetMovimientosCuenta")
    txns = [_to_transaction(it) for it in (model.get("Movimientos") or [])]
    return MovementsPage(
        transactions=txns,
        page=int(model.get("NumeroPagina", 0) or 0),
        has_more=int(model.get("CantidadMovimientosRestantes", 0) or 0) > 0,
    )


def _to_transaction(it: dict[str, Any]) -> Transaction:
    credit = _num(it.get("ImporteCredito")) or 0.0
    debit = _num(it.get("ImporteDebito")) or 0.0      # already negative
    return Transaction(
        date=it.get("Fecha", ""),
        description=(it.get("DescripcionAMostrar") or "").strip(),
        amount=credit + debit,
        currency=_ccy_from_label(it.get("ImporteCreditoLabel", ""),
                                 it.get("ImporteDebitoLabel", "")),
        voucher=None,                                  # no comprobante; ID kept in raw
        balance_after=(float(it["SaldoParcial"]) if isinstance(it.get("SaldoParcial"), (int, float))
                       else _num(it.get("SaldoParcialLabel"))),
        raw=it,
    )


MOVIMIENTOS_CUENTA = Operation(
    name="get_movimientos_cuenta",
    description="Movements for an account (browser-driven: SSO token can't be replayed).",
    build=_build_movimientos_cuenta,    # documents the underlying SPA request
    parse=_parse_movimientos_cuenta,    # reused by the browser path
    transport="browser",
    read_post=True,
)


# ---------------------------------------------------------------------------
# Registry — the read-only data operations a future MCP server enumerates.
# LOGIN is intentionally NOT here: per project decision, session establishment
# goes through the Playwright fallback (galicia.fallback.playwright_login), which
# seeds cookies into the Session before any of these run. The MCP server owns
# that authenticated Session and exposes one tool per entry below.
# ---------------------------------------------------------------------------
# Movements go first: that browser run logs in again if the saved cookies expired, and
# saves the new ones, which balances then use.
REGISTRY: dict[str, Operation] = {
    op.name: op for op in (MOVIMIENTOS_CUENTA, SECCION_MIS_CUENTAS)
}
