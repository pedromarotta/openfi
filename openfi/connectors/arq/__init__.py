"""ARQ Finance (DolarApp) connector — transactions via the EMAIL channel.

Registers only when IMAP creds are set (ARQ_IMAP_USER/PASSWORD or shared
GMAIL_USER/GMAIL_APP_PASSWORD). Shares the mailbox with other email connectors.
"""

from __future__ import annotations

from openfi.core.registry import ConnectorSpec, register

from .config import ArqSettings, load_settings
from .operations import make_registry


def _build_session(settings: ArqSettings):
    from .email_fetch import connect
    return connect(settings)


def setup() -> None:
    s = load_settings()
    if s.imap_user and s.imap_password:
        register(ConnectorSpec(
            name="arq",
            load_settings=load_settings,
            build_session=_build_session,
            registry=make_registry(),
            cadence="daily",
        ))


setup()
