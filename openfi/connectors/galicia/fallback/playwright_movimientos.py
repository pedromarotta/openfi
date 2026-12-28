"""Browser-driven movements (the unavoidable-SSO path).

Unlike balances — which replay fast over curl via
operations.get_seccion_mis_cuentas — movements live behind a stateful SSO +
profile-selection handshake on the cuentas host. Its per-session `tokenML`
(POST /Navigation/SSOEntryPoint) is minted fresh each time and cannot be
replayed over curl (a direct call returns IsError/CerrarSesion and closes the
session). So movements are obtained by driving a real browser: log in (or reuse
a live session), click the account in the dashboard — which runs the SSO chain
LinkToMovimientos -> SSOEntryPoint -> /cuentas/Perfil... — and intercept the
GetMovimientosCuenta response the SPA fires.

Requires the optional dependency:
    pip install playwright && playwright install chromium
"""

from __future__ import annotations

from openfi.core.errors import AuthError
from openfi.core.models import MovementsPage
from openfi.core.session import Response

from ..config import Settings
from .playwright_login import load_cookies, on_login_page, save_cookies, submit_login


def _logged_out(url: str) -> bool:
    return on_login_page(url) or "sesionexpirada" in url or "CierreSesion" in url


def fetch_movimientos_raw(
    settings: Settings,
    *,
    account_index: int = 0,
    fd: str | None = None,
    fh: str | None = None,
    motivo: str = "Todos",
    pagina: int = 0,
    headless: bool = False,
    reuse_session: bool = True,
    capture_to: str | None = None,
    login_timeout_ms: int = 300_000,
) -> str:
    """Drive the browser to movements and return the raw GetMovimientosCuenta body.

    account_index: which account box in the dashboard "Mis Cuentas" list to open
    (DOM order; pair with get_seccion_mis_cuentas to know which is which).
    fd / fh: optional date range (dd/mm/yyyy). If given (or a non-zero pagina),
    we re-query GetMovimientosCuenta from inside the authenticated browser context
    with those params — the account selection above establishes the cuentas
    session, so this in-context POST carries the right session/cookies. If
    omitted, we return the default-range response the SPA fires on account-click.
    motivo / pagina: passed through to the date-filtered query.
    reuse_session: try saved cookies first; only log in if expired (no MFA on
    this device — login is seamless).
    capture_to: optional path to also write the raw body (for fixtures).

    One attempt — raises on failure rather than retrying.
    """
    from playwright.sync_api import sync_playwright  # lazy import

    settings.require("base_url")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless)
        ctx = browser.new_context()
        if reuse_session:
            cookies = load_cookies()
            if cookies:
                ctx.add_cookies(cookies)
        page = ctx.new_page()

        page.goto(f"{settings.base_url}/inicio", wait_until="domcontentloaded", timeout=60_000)

        # Session dead/absent -> log in (seamless; no MFA prompt on this device).
        if _logged_out(page.url):
            page.goto(f"{settings.base_url}/login", wait_until="domcontentloaded")
            submit_login(page, settings, login_timeout_ms)
            page.goto(f"{settings.base_url}/inicio", wait_until="domcontentloaded", timeout=60_000)
            if _logged_out(page.url):
                raise AuthError("Galicia login failed: sent back to the login page.")

        # Refresh saved cookies so the fast curl balances path keeps working.
        try:
            save_cookies(ctx.cookies())
        except Exception:
            pass

        # Select the account, then intercept the movements XHR the SSO chain fires.
        # This also establishes the selected-account session on the cuentas host.
        page.wait_for_selector(".sm-box", timeout=30_000)
        with page.expect_response(
            lambda r: "GetMovimientosCuenta" in r.url, timeout=60_000
        ) as info:
            page.locator(".sm-box").nth(account_index).click()
        text = info.value.text()

        # Date-range / pagination query: re-issue from the authenticated context.
        if (fd and fh) or pagina:
            resp = page.context.request.post(
                f"{settings.cuentas_url}/Cuentas/GetMovimientosCuenta",
                form={
                    "fd": fd or "",
                    "fh": fh or "",
                    "motivo": motivo,
                    "pagina": str(pagina),
                },
                headers={
                    "X-Requested-With": "XMLHttpRequest",
                    "Accept": "application/json, text/javascript, */*; q=0.01",
                    "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
                    "Origin": settings.cuentas_url,
                    "Referer": f"{settings.cuentas_url}/cuentas/mis-cuentas",
                },
            )
            text = resp.text()
        browser.close()

    if capture_to:
        with open(capture_to, "w", encoding="utf-8") as fh_out:
            fh_out.write(text)
    return text


def fetch_movimientos(
    settings: Settings,
    *,
    account_index: int = 0,
    fd: str | None = None,
    fh: str | None = None,
    motivo: str = "Todos",
    pagina: int = 0,
    headless: bool = False,
    reuse_session: bool = True,
) -> MovementsPage:
    """Browser-driven movements, parsed. Mirrors operations.run()'s return type so
    a future MCP tool can expose it identically to the curl-replay operations.

    fd / fh (dd/mm/yyyy) optionally filter by date range; pagina pages through."""
    from ..operations import _parse_movimientos_cuenta

    text = fetch_movimientos_raw(
        settings, account_index=account_index, fd=fd, fh=fh, motivo=motivo,
        pagina=pagina, headless=headless, reuse_session=reuse_session,
    )
    resp = Response(status_code=200, headers={}, text=text, url="browser://GetMovimientosCuenta")
    return _parse_movimientos_cuenta(resp)
