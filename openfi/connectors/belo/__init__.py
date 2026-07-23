"""Belo connector — transactions via the EMAIL channel.

Belo is app-only and RASP-hardened (SSL pinning + PairIP + root detection), so a
live API connector is impractical (see memory belo-native-app-only). Instead we
reconstruct the ledger from the receipt email Belo sends for every operation:
`build_session` opens the user's mailbox over IMAP and the `get_transactions` op
fetches + parses `transaction@belo.app` messages.

Registers only when IMAP creds are set (BELO_IMAP_USER/PASSWORD or GMAIL_USER/
GMAIL_APP_PASSWORD), so it stays hidden until configured.
"""

from __future__ import annotations

from openfi.core.registry import ConnectorSpec, register

from .config import BeloSettings, load_settings
from .operations import make_registry


def _build_session(settings: BeloSettings):
    from .email_fetch import connect
    return connect(settings)


def setup() -> None:
    s = load_settings()
    if s.imap_user and s.imap_password:
        register(ConnectorSpec(
            name="belo",
            load_settings=load_settings,
            build_session=_build_session,
            registry=make_registry(),
            cadence="daily",
        ))


setup()
