"""Playwright login fallback — LOGIN ONLY.

Strategy (per the project decision): do NOT reverse-engineer login.js or
replicate Galicia's client-side RSA+AES encryption. Instead, drive a real
browser so the page itself performs the encryption and any MFA/OTP, then lift
the resulting session cookies and seed them into a fast curl_cffi Session. Every
read-only data call (get_seccion_mis_cuentas, get_movimientos_cuenta, ...) then
runs over the normal HTTP path — the browser is used purely to obtain cookies.

Galicia spans two hosts after login: onlinebanking.* (dashboard) and cuentas.*
(movements, reached via SSO). We visit both so cookies for each are captured.

Requires the optional dependency:
    pip install playwright && playwright install chromium

Nothing here is imported by the core package; it stays out of the hot path.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from openfi.core.errors import AuthError
from openfi.core.session import Session, make_session

from ..config import Settings

# In the current directory, like finance.db. Matches the *.storage.json gitignore
# rule — cookies stay local, never committed.
COOKIE_FILE = Path("galicia.storage.json")


def fill_login_form(page, settings: Settings) -> None:
    """Type the 3 credentials with REAL keystrokes and wait for the submit button.

    Galicia gates #submitButton behind jQuery-validate's onkeyup handler, so
    page.fill() (which only sets the value) leaves the button disabled. We type
    char-by-char so keyup fires and validation enables the button. Selectors are
    confirmed from the captured login HTML — note BOTH UserName and Password are
    type=password, and submit is a type=button calling SubmitLoginForm(), so we
    target by id.
    """
    for sel, value in (
        ("#DocumentNumber", settings.dni),   # DNI     (type=number)
        ("#UserName", settings.usuario),     # usuario (type=password)
        ("#Password", settings.clave),       # clave   (type=password)
    ):
        field = page.locator(sel)
        field.click()
        field.press_sequentially(value, delay=30)
    page.locator("#Password").press("Tab")   # blur -> final validation pass
    # Wait for jQuery-validate to enable the button before clicking it.
    page.wait_for_selector("#submitButton:not([disabled])", timeout=20_000)


def on_login_page(url: str) -> bool:
    return "/login" in url.lower()          # the form posts to /Users/LogIn


def submit_login(page, settings: Settings, timeout_ms: int) -> None:
    """Fill the form on /login and submit it ONCE. Raises AuthError if we're still
    there after the wait, which leaves time to clear an MFA step by hand."""
    fill_login_form(page, settings)              # types + waits for enabled button
    page.click("#submitButton")                  # onclick=SubmitLoginForm()
    try:
        page.wait_for_url(lambda url: not on_login_page(url), timeout=timeout_ms)
    except Exception as e:
        # We may have left /login and only the landing page was slow to load.
        if on_login_page(page.url):
            raise AuthError("Galicia login failed: still on the login page. Check "
                            "GALICIA_DNI / GALICIA_USUARIO / GALICIA_CLAVE before "
                            "syncing again.") from e


def login_and_get_cookies(
    settings: Settings,
    *,
    headless: bool = False,
    timeout_ms: int = 300_000,
) -> list[dict[str, Any]]:
    """Open a real browser, complete login (+MFA by hand if needed), return all
    context cookies as Playwright dicts (name/value/domain/path/secure).

    Runs headed by default so you can clear an OTP/MFA prompt the first time.
    """
    from playwright.sync_api import sync_playwright  # lazy import

    settings.require("dni", "usuario", "clave", "base_url")

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless)
        context = browser.new_context()
        page = context.new_page()
        page.goto(f"{settings.base_url}/login", wait_until="domcontentloaded")

        submit_login(page, settings, timeout_ms)

        # Touch the cuentas host so its SSO cookies are issued into the context.
        try:
            page.goto(f"{settings.cuentas_url}/cuentas/mis-cuentas",
                      wait_until="domcontentloaded", timeout=30_000)
        except Exception:
            pass  # cookies from onlinebanking alone may still be enough

        cookies = context.cookies()
        browser.close()

    if not cookies:
        raise RuntimeError("No cookies captured — did login complete?")
    return cookies


def session_from_browser_login(
    settings: Settings,
    *,
    headless: bool = False,
    persist: bool = True,
) -> Session:
    """Browser-login once, then return a curl_cffi Session seeded with the cookies.

    With persist=True the cookies are saved locally (gitignored) so subsequent
    runs can skip the browser via session_from_saved_cookies().
    """
    cookies = login_and_get_cookies(settings, headless=headless)
    if persist:
        save_cookies(cookies)
    return seed_session(settings, cookies)


def seed_session(settings: Settings, cookies: list[dict[str, Any]]) -> Session:
    """Build a fresh Session (curl_cffi by default) and seed it with cookies."""
    session = make_session(settings)
    n = session.seed_cookies(cookies)
    if n == 0:
        raise RuntimeError("Seeded 0 cookies into the session.")
    return session


def save_cookies(cookies: list[dict[str, Any]], path: Path = COOKIE_FILE) -> Path:
    # Cookies are a live login: make the file private before anything is in it.
    path.touch(mode=0o600)
    path.chmod(0o600)
    path.write_text(json.dumps(cookies, indent=2), encoding="utf-8")
    return path


def load_cookies(path: Path = COOKIE_FILE) -> list[dict[str, Any]] | None:
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def session_from_saved_cookies(settings: Settings) -> Session | None:
    """Reuse previously saved cookies, if any. Returns None if none on disk.

    Cookies expire — if data calls start returning login/expired responses,
    delete galicia.storage.json and re-run session_from_browser_login().
    """
    cookies = load_cookies()
    if not cookies:
        return None
    return seed_session(settings, cookies)
