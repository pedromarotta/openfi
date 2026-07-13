"""Read-only write-guard (connector-agnostic).

The point of this project is observation, not action. The guard sits in the
request path and refuses anything that could move money or change account state
while read-only mode is on. Authentication POSTs are explicitly allowlisted
because login is a prerequisite for reading.

Connectors extend the mutating vocabulary by passing `extra_mutating=` to
`check()` (e.g. Belo: swap/withdraw/sell/buy; Balanz: operar/comprar/vender).
"""

from __future__ import annotations

import re

from .errors import WriteGuardError

READ_METHODS = {"GET", "HEAD", "OPTIONS"}

# POST/PUT paths needed purely to establish/refresh a session. Substrings,
# matched case-insensitively against the request path.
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
# GetMovimientosCuenta). Matched as substrings, case-insensitive.
READ_POST_ALLOWLIST = (
    "release_report",
    "settlement_report",
    "bank_report",
)

# Known read-only endpoints whose path happens to contain a scary substring but
# which only GENERATE/FETCH a document — no state change. They are exempt from
# the mutating-hint paranoia below. e.g. IBKR's Flex Web Service "SendRequest" is
# a GET that asks for a statement to be generated; "Send" trips the "send" hint.
# Matched as substrings, case-insensitive.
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

    read_post_ok: set by operations that are declared read-only but use POST to
    fetch data (e.g. .NET endpoints like /Dashboard/GetSeccion...).
    extra_mutating: per-connector additional mutating-path substrings.
    Mutating-looking paths are refused even when read_post_ok is True.
    """
    method = method.upper()

    # Always refuse obviously-mutating paths, regardless of mode or read_post_ok —
    # unless the path is a known read-only endpoint that merely contains a scary
    # substring (e.g. IBKR FlexWebService/SendRequest).
    if not _path_matches(path, SAFE_READ_PATHS) and \
            _path_matches(path, MUTATING_HINTS + tuple(extra_mutating)):
        raise WriteGuardError(
            f"Refusing {method} {path}: path looks state-mutating. "
            f"This project is read-only."
        )

    if not read_only:
        return

    if method in READ_METHODS:
        return

    if _path_matches(path, AUTH_ALLOWLIST):
        return

    # Declared read-only document generation (reports) — whitelisted regardless
    # of read_post_ok (already cleared the mutating-hint check above).
    if method == "POST" and _path_matches(path, READ_POST_ALLOWLIST):
        return

    # A declared read-only operation may POST to fetch data.
    if read_post_ok and method == "POST":
        return

    raise WriteGuardError(
        f"Refusing {method} {path} in read-only mode. "
        f"Allowed: {sorted(READ_METHODS)}, auth paths {AUTH_ALLOWLIST!r}, "
        f"and POSTs from operations declared read_only. "
        f"Set <CONNECTOR>_READ_ONLY=false to override (and be sure you mean it)."
    )


def path_of(url: str) -> str:
    """Extract just the path+query of a URL for guard matching."""
    m = re.match(r"^[a-z]+://[^/]+(/.*)?$", url, re.IGNORECASE)
    return (m.group(1) or "/") if m else url
