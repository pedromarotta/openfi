"""mitmproxy addon — capture the Belo native-app API traffic.

Belo is native-app-only (no web app), so the only way to learn its holdings
endpoint + auth is to proxy the phone through mitmproxy and watch the app talk.
This addon does three things while you drive the app:

  1. Prints a live one-line summary of every request (method, host, path, and
     whether an Authorization header is present) so you can spot Belo's API host
     even if it isn't obviously named.
  2. When a flow looks Belo-ish (host or path matches the hints below), it dumps
     the FULL request+response — URL, headers (incl. auth), body — to a JSON file
     under captures/belo/ so we can inspect replayability afterwards.
  3. Writes an auth-summary line telling us, at a glance, which OUTCOME we're in:
     a bearer/JWT token (likely replayable) vs a signed/custom scheme.

Run:
    mitmdump -s tools/belo_capture.py --listen-host 0.0.0.0 --listen-port 8080

Then point the phone's Wi-Fi HTTP proxy at <this-mac-ip>:8080, install+trust the
mitmproxy CA from http://mitm.it on the phone, open Belo, and tap the wallet.

Nothing here is imported by the openfi package — it's a standalone capture tool.
"""

from __future__ import annotations

import json
from pathlib import Path

from mitmproxy import http

# Host/path substrings that likely belong to Belo's API. Broad on purpose — we
# refine once we see the real host. (Add the real host here after first sight.)
_BELO_HOST_HINTS = ("belo", )
_HOLDINGS_PATH_HINTS = (
    "balance", "wallet", "portfolio", "holding", "asset", "account", "crypto",
)

_OUT_DIR = Path("captures/belo")
_OUT_DIR.mkdir(parents=True, exist_ok=True)
_INDEX = _OUT_DIR / "_index.log"

# Auth header names worth surfacing to judge replayability (Outcome 1 vs 2).
_AUTH_HEADERS = ("authorization", "x-api-key", "x-auth-token", "cookie",
                 "x-signature", "x-timestamp", "x-nonce", "x-device", "x-attest")


def _is_belo(flow: http.HTTPFlow) -> bool:
    host = flow.request.pretty_host.lower()
    if any(h in host for h in _BELO_HOST_HINTS):
        return True
    # Only treat generic paths as Belo if the host is at least API-ish, to avoid
    # dumping every app on the phone. Tighten by editing _BELO_HOST_HINTS once the
    # real host is known.
    return False


def _looks_like_holdings(flow: http.HTTPFlow) -> bool:
    path = flow.request.path.lower()
    return any(h in path for h in _HOLDINGS_PATH_HINTS)


def _auth_kind(headers) -> str:
    """One-word verdict on the auth scheme to hint at replayability."""
    auth = headers.get("authorization", "")
    signed = any(headers.get(h) for h in ("x-signature", "x-nonce", "x-attest",
                                          "x-device-token", "x-attestation"))
    if signed:
        return "SIGNED/ATTESTED (likely NOT replayable — Outcome 2)"
    low = auth.lower()
    if low.startswith("bearer "):
        # crude JWT sniff: three dot-separated segments
        tok = auth.split(None, 1)[1] if " " in auth else ""
        return ("BEARER-JWT (likely replayable — Outcome 1)"
                if tok.count(".") == 2 else "BEARER-opaque (maybe replayable)")
    if low.startswith("basic "):
        return "BASIC (replayable — Outcome 1)"
    if headers.get("x-api-key"):
        return "API-KEY header (likely replayable — Outcome 1)"
    if headers.get("cookie"):
        return "COOKIE session (replayable while cookie valid)"
    return "none/unknown"


def request(flow: http.HTTPFlow) -> None:
    r = flow.request
    has_auth = "🔑" if any(r.headers.get(h) for h in _AUTH_HEADERS) else "  "
    tag = " <== BELO" if _is_belo(flow) else ""
    print(f"{has_auth} {r.method:<6} {r.pretty_host}{r.path[:70]}{tag}")


def response(flow: http.HTTPFlow) -> None:
    if not _is_belo(flow):
        return
    r, resp = flow.request, flow.response
    holdings = _looks_like_holdings(flow)
    auth_verdict = _auth_kind(r.headers)

    # Safe filename from method + path.
    slug = (r.method + "_" + r.path).strip("/").replace("/", "_")[:80]
    slug = "".join(c if c.isalnum() or c in "._-" else "_" for c in slug)
    prefix = "HOLDINGS_" if holdings else ""
    out = _OUT_DIR / f"{prefix}{slug}.json"

    try:
        body_text = resp.get_text(strict=False) if resp else ""
    except Exception:
        body_text = "<binary>"

    record = {
        "request": {
            "method": r.method,
            "url": r.pretty_url,
            "host": r.pretty_host,
            "path": r.path,
            "headers": dict(r.headers),
            "body": r.get_text(strict=False) if r.content else "",
        },
        "response": {
            "status": resp.status_code if resp else None,
            "headers": dict(resp.headers) if resp else {},
            "body": body_text,
        },
        "auth_verdict": auth_verdict,
    }
    out.write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")

    line = (f"CAPTURED {'[HOLDINGS] ' if holdings else ''}{r.method} {r.path} "
            f"-> {resp.status_code if resp else '?'} | auth: {auth_verdict} "
            f"| file: {out}")
    print("\n>>> " + line + "\n")
    with _INDEX.open("a", encoding="utf-8") as f:
        f.write(line + "\n")
