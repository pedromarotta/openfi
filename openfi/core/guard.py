"""Read-only write-guard (connector-agnostic).

The point of this project is observation, not action. The guard sits in the
request path and refuses anything that could move money or change account state
while read-only mode is on. Reads (GET/HEAD/OPTIONS) pass; a POST passes only if
it logs in, generates a known report, or is marked as a read: `read_post=True` on
its operation, or `read_post_ok=True` on the request when a driver sends it. A POST
to a path that looks like a transfer, payment or order is refused even if a
connector marks it as a read.

What runs in a browser (Playwright: the Galicia login and movements, and Belo)
doesn't go through here. A connector can block more words by passing
`extra_mutating=` to `check()`.
"""

from __future__ import annotations

import re

from .errors import WriteGuardError

READ_METHODS = {"GET", "HEAD", "OPTIONS"}

# POST paths needed purely to establish/refresh a session. The LAST path segment
# must equal one of these (case-insensitive): /oauth/token yes, /oauth/withdraw no.
AUTH_ALLOWLIST = (
    "login",
    "auth",
    "token",
    "oauth",
    "session",
    "otp",
    "mfa",
    "challenge",
)

# POST paths that GENERATE a read-only document (no money moves) — declared read
# operations. e.g. Mercado Pago's account-money reports: a POST creates the
# report, then GETs poll/download it (same read-POST category as Galicia's
# GetMovimientosCuenta). Matched as substrings of the path (not the query),
# case-insensitive.
READ_POST_ALLOWLIST = (
    "release_report",
    "settlement_report",
    "bank_report",
)

# Known read-only endpoints whose path happens to contain a scary substring but
# which only GENERATE/FETCH a document — no state change. They are exempt from
# the mutating-hint paranoia below. e.g. IBKR's Flex Web Service "SendRequest" is
# a GET that asks for a statement to be generated; "Send" trips the "send" hint.
# GET only. Matched as substrings of the path (not the query), case-insensitive.
SAFE_READ_PATHS = (
    "flexwebservice",
)

# Substrings that strongly imply a state change — blocked even if someone
# accidentally wires them up. Defense in depth on top of the method check.
MUTATING_HINTS = (
    "transfer",
    "transferencia",
    "pago",
    "payment",
    "pay",
    "debin",
    "send",
    "envio",
    "alta",
    "baja",
    "delete",
    "cancel",
)

# Also blocked for anything but a plain read. GETs keep these: listing orders or
# trades is reading.
MUTATING_HINTS_WRITE = (
    "withdraw",
    "retiro",
    "extraccion",
    "swap",
    "order",
    "trade",
    "buy",
    "sell",
    "wire",
)


def _path_matches(path: str, needles: tuple[str, ...]) -> bool:
    low = path.lower()
    return any(n in low for n in needles)


def check(
    method: str,
    path: str,
    read_only: bool,
    *,
    read_post_ok: bool = False,
    extra_mutating: tuple[str, ...] = (),
) -> None:
    """Raise WriteGuardError if this request is not permitted in the current mode.

    path: path plus query. The mutating words are looked for in both; the
    exceptions that let a request through only look at the path.
    read_post_ok: the POST only fetches data (e.g. .NET endpoints like
    /Dashboard/GetSeccion...). Set for operations declared `read_post=True`, and by
    drivers on their own requests.
    extra_mutating: per-connector additional mutating-path substrings.
    Mutating-looking paths are refused even when read_post_ok is True, and even
    when read_only is False.
    """
    method = method.upper()
    bare = re.split(r"[?#]", path, maxsplit=1)[0]

    hints = MUTATING_HINTS + tuple(extra_mutating)
    if method not in READ_METHODS:
        hints += MUTATING_HINTS_WRITE

    # Always refuse obviously-mutating paths, regardless of mode or read_post_ok —
    # unless the path is a known read-only endpoint that merely contains a scary
    # substring (e.g. IBKR FlexWebService/SendRequest).
    safe_read = method == "GET" and _path_matches(bare, SAFE_READ_PATHS)
    if not safe_read and _path_matches(path, hints):
        raise WriteGuardError(
            f"Refusing {method} {path}: path looks state-mutating. "
            f"This project is read-only."
        )

    if not read_only:
        return

    if method in READ_METHODS:
        return

    if method == "POST" and bare.rstrip("/").rsplit("/", 1)[-1].lower() in AUTH_ALLOWLIST:
        return

    # Declared read-only document generation (reports) — whitelisted regardless
    # of read_post_ok (already cleared the mutating-hint check above).
    if method == "POST" and _path_matches(bare, READ_POST_ALLOWLIST):
        return

    # A POST marked as a read may fetch data.
    if read_post_ok and method == "POST":
        return

    raise WriteGuardError(
        f"Refusing {method} {path} in read-only mode. "
        f"Allowed: {sorted(READ_METHODS)}, and POSTs whose path ends in one of "
        f"{AUTH_ALLOWLIST!r}. If this POST only fetches data, set read_post=True "
        f"on its Operation, or read_post_ok=True on the request if a driver sends it. "
        f"Set <CONNECTOR>_READ_ONLY=false to override (and be sure you mean it)."
    )


def path_of(url: str) -> str:
    """Extract just the path+query of a URL for guard matching."""
    m = re.match(r"^[a-z]+://[^/]+(/.*)?$", url, re.IGNORECASE)
    return (m.group(1) or "/") if m else url
