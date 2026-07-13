"""Typed errors so callers (and a future MCP layer) can branch on failure mode.

`ConnectorError` is the shared base. Connectors may subclass it (e.g. galicia's
`GaliciaError = ConnectorError` alias) but the cross-cutting layers (storage,
sync) only need these.
"""


class ConnectorError(Exception):
    """Base for everything a connector raises."""


class AuthError(ConnectorError):
    """Login failed or session expired (bad creds, MFA required, token stale)."""


class BlockedError(ConnectorError):
    """Anti-bot / WAF block (403, challenge page, JA3 mismatch).

    On the direct-replay path this is the signal to fall back to a browser
    (Playwright) driver.
    """


class WriteGuardError(ConnectorError):
    """A request was blocked because it looked state-mutating in read-only mode."""
