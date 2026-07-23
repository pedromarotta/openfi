"""Stateful Belo login probe — discover/confirm the live auth flow, step by step.

Belo (Expo/React Native) talks to https://api.belo.app with a plain Bearer JWT —
no request signing, no attestation, only SSL pinning (irrelevant to us as a
*direct* client). Surface recovered by static analysis of the APK's Hermes bundle;
this confirms the exact login -> challenge/OTP -> token flow LIVE and captures a
real /balances body to validate parse_holdings.

Reads creds from .env (BELO_USER = email, BELO_PASS = password). Rate-limited API
(429), so one step per run, you drive:

    python tools/belo_login_probe.py login          # step 1: email+password
    python tools/belo_login_probe.py verify 123456  # step 2: paste emailed OTP
    python tools/belo_login_probe.py balances        # step 3: fetch holdings

State (cookies + challenge + tokens) persists in belo.state.json between steps.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import curl_cffi
from dotenv import load_dotenv

BASE = "https://api.belo.app"
APP_VERSION = "7.20.3"
BASE_HEADERS = {
    "Content-Type": "application/json",
    "Accept": "application/json, text/plain, */*",
    "X-APP-VERSION": APP_VERSION,
    "X-RELEASE-APP-VERSION": APP_VERSION,
    "X-Client-Info": f"belo-android/{APP_VERSION}",
    "User-Agent": "okhttp/4.12.0",
}
STATE = Path("belo.state.json")
CAP_DIR = Path("captures/belo")


def _load_state() -> dict:
    return json.loads(STATE.read_text()) if STATE.exists() else {}


def _save_state(st: dict) -> None:
    STATE.write_text(json.dumps(st, indent=2, ensure_ascii=False), encoding="utf-8")


def _sess(cookies: dict | None = None):
    s = curl_cffi.Session(impersonate="chrome", timeout=30)
    for k, v in (cookies or {}).items():
        s.cookies.set(k, v)
    return s


def _show(label: str, r) -> dict | list | None:
    print(f"\n=== {label}: HTTP {r.status_code} ===")
    for h in ("content-type", "x-belo-session-id", "set-cookie", "www-authenticate"):
        if h in r.headers:
            print(f"  {h}: {str(r.headers[h])[:160]}")
    try:
        data = json.loads(r.text)
        print(json.dumps(data, indent=2, ensure_ascii=False)[:2500])
        return data
    except Exception:
        print(r.text[:1200])
        return None


def _extract_tokens(d) -> dict | None:
    if not isinstance(d, dict):
        return None
    for scope in (d, d.get("data"), d.get("tokens"), d.get("session"), d.get("result")):
        if isinstance(scope, dict) and scope.get("accessToken"):
            return {"accessToken": scope["accessToken"],
                    "refreshToken": scope.get("refreshToken"),
                    "tokenType": scope.get("tokenType", "Bearer")}
    return None


def _creds() -> tuple[str, str]:
    load_dotenv(override=False)
    e = os.getenv("BELO_USER", "").strip()
    p = os.getenv("BELO_PASS", "").strip()
    if not e or not p:
        print("Set BELO_USER (email) and BELO_PASS in .env first.", file=sys.stderr)
        raise SystemExit(1)
    return e, p


def cmd_login() -> int:
    email, password = _creds()
    s = _sess()
    # API validator (superstruct) requires `username` (= the login email).
    r = s.post(f"{BASE}/auth/login", headers=BASE_HEADERS,
               json={"username": email, "password": password})
    d = _show("login", r)
    st = {"cookies": {c.name: c.value for c in s.cookies.jar},
          "login_response": d, "email": email}
    tok = _extract_tokens(d)
    if tok:
        st["tokens"] = tok
        print("\n[+] Tokens returned directly — no OTP needed. Run: ... balances")
    else:
        # capture challenge id under any common key
        cid = None
        if isinstance(d, dict):
            for k in ("challengeId", "challenge_id", "id", "loginChallengeId", "token"):
                if d.get(k):
                    cid = d[k]
                    break
                for sc in (d.get("data"), d.get("challenge")):
                    if isinstance(sc, dict) and sc.get(k):
                        cid = sc[k]
                        break
        st["challenge_id"] = cid
        print(f"\n[i] No tokens yet -> OTP/challenge step. challenge_id={cid!r}. "
              f"Check email, then run: ... verify <code>")
    _save_state(st)
    return 0


def cmd_verify(code: str) -> int:
    st = _load_state()
    email = st.get("email") or _creds()[0]
    s = _sess(st.get("cookies"))
    payload = {"email": email, "code": code}
    if st.get("challenge_id"):
        payload["challengeId"] = st["challenge_id"]
    # Try the most likely verify endpoints in order; stop on first non-4xx/token.
    for path in ("/auth/login/verify", "/auth/verify", "/auth/login/challenge",
                 "/auth/otp/verify", "/auth/mfa/verify", "/auth/login"):
        r = s.post(f"{BASE}{path}", headers=BASE_HEADERS, json=payload)
        d = _show(f"verify {path}", r)
        tok = _extract_tokens(d)
        if tok:
            st["tokens"] = tok
            st["cookies"] = {c.name: c.value for c in s.cookies.jar}
            _save_state(st)
            print(f"\n[+] Tokens obtained via {path}. Run: ... balances")
            return 0
        if r.status_code < 400:
            print(f"[i] {path} accepted (no tokens in body) — inspect above.")
    print("\n[!] No tokens. Paste the login+verify JSON so we can fix the shape.")
    return 3


def cmd_balances() -> int:
    st = _load_state()
    tok = st.get("tokens")
    if not tok:
        print("No tokens in state — run login/verify first.", file=sys.stderr)
        return 1
    s = _sess(st.get("cookies"))
    auth = {**BASE_HEADERS, "Authorization": f"Bearer {tok['accessToken']}"}
    r = s.get(f"{BASE}/balances", headers=auth)
    _show("balances", r)
    if r.ok:
        CAP_DIR.mkdir(parents=True, exist_ok=True)
        (CAP_DIR / "holdings_real.json").write_text(r.text, encoding="utf-8")
        print(f"[+] Saved {CAP_DIR/'holdings_real.json'}")
        try:
            from openfi.connectors.belo.operations import parse_holdings
            from openfi.core.session import Response
            hs = parse_holdings(Response(r.status_code, {}, r.text, "probe://"))
            print(f"[+] parse_holdings -> {len(hs)} holdings:")
            for h in hs[:25]:
                print(f"    {h.symbol:<8} qty={h.quantity:<18} val={h.market_value} {h.currency}")
        except Exception as e:
            print(f"[i] parse_holdings needs a tweak for the real shape: {e}")
    return 0


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 0
    cmd, *rest = argv
    if cmd == "login":
        return cmd_login()
    if cmd == "verify":
        if not rest:
            print("usage: ... verify <code>", file=sys.stderr)
            return 1
        return cmd_verify(rest[0])
    if cmd == "balances":
        return cmd_balances()
    print(f"unknown command {cmd!r}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
