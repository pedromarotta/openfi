"""Belo holdings scrape via Playwright (no public API).

⚠️ DEFERRED / PLACEHOLDER: Belo is native-app-only (no web app), so this
Playwright web-scrape path does NOT work. Resolution is a mitmproxy capture of
the native app's API (then likely an API connector or a manual-snapshot import).
Kept only as scaffolding; parse_holdings + tests are the real, reusable part.
See memory belo-native-app-only.


Strategy mirrors the Galicia browser flow: log into the web app (clear any OTP by
hand on first run, headed), reuse cookies thereafter, navigate to the wallet, and
intercept the holdings XHR — returning its raw JSON body for parse_holdings(). If
the SPA renders holdings server-side instead of via XHR, fall back to returning
the page HTML and parse the DOM.

Everything marked TODO(confirm) needs a real capture session to pin down: the
login origin, the form selectors, the OTP flow, and the holdings XHR URL. Until
then this driver is a best-effort scaffold and the fixture is synthetic.

Requires: pip install playwright && playwright install chromium
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .. import config as belo_config

# In the current directory, like finance.db. Matches the *.storage.json gitignore rule.
COOKIE_FILE = Path("belo.storage.json")

# TODO(confirm): the holdings XHR URL substring to intercept (from a capture).
_HOLDINGS_URL_HINTS = ("balances", "wallet", "portfolio", "holdings", "assets")


def save_cookies(cookies: list[dict[str, Any]], path: Path = COOKIE_FILE) -> Path:
    # Cookies are a live login: make the file private before anything is in it.
    path.touch(mode=0o600)
    path.chmod(0o600)
    path.write_text(json.dumps(cookies, indent=2), encoding="utf-8")
    return path


def load_cookies(path: Path = COOKIE_FILE) -> list[dict[str, Any]] | None:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def fetch_holdings_raw(
    settings: belo_config.BeloSettings,
    *,
    headless: bool = False,
    reuse_session: bool = True,
    capture_to: str | None = None,
    login_timeout_ms: int = 300_000,
) -> str:
    """Drive the browser to the Belo wallet and return the raw holdings body.

    One attempt — raises on failure. `capture_to` also writes the raw body so you
    can build the real fixture via tools/redact_response.py on first success.
    """
    from playwright.sync_api import sync_playwright  # lazy import

    settings.require("user", "password", "base_url")

    captured: dict[str, str] = {}
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless)
        ctx = browser.new_context()
        if reuse_session and (cookies := load_cookies()):
            ctx.add_cookies(cookies)
        page = ctx.new_page()

        def on_resp(r):
            if any(h in r.url.lower() for h in _HOLDINGS_URL_HINTS) and "json" in \
                    r.headers.get("content-type", ""):
                try:
                    captured["body"] = r.text()
                except Exception:
                    pass

        page.on("response", on_resp)
        page.goto(settings.base_url, wait_until="domcontentloaded", timeout=60_000)

        # TODO(confirm): real selectors + login/OTP flow from a capture session.
        #   page.fill("input[name=email]", settings.user)
        #   page.fill("input[type=password]", settings.password)
        #   page.click("button[type=submit]")
        #   page.wait_for_url(lambda u: "/login" not in u, timeout=login_timeout_ms)
        #   page.goto(f"{settings.base_url}/wallet", wait_until="networkidle")
        # If OTP is required and headless=False, complete it by hand; the wait
        # above continues once the URL/selector matches.

        try:
            save_cookies(ctx.cookies())
        except Exception:
            pass
        page.wait_for_timeout(3_000)  # let any holdings XHR fire
        browser.close()

    body = captured.get("body")
    if not body:
        raise RuntimeError(
            "Belo: no holdings XHR intercepted. Confirm the login flow + the "
            "holdings URL hint (or switch to DOM parsing) via a capture session."
        )
    if capture_to:
        Path(capture_to).write_text(body, encoding="utf-8")
    return body
