"""Connector registrations.

Importing this package registers every available connector's ConnectorSpec into
core.registry.CONNECTORS. The CLI / sync layer import `connectors` first so the
registry is populated.
"""

from . import galicia  # noqa: F401  (registers the galicia spec on import)
from . import mercadopago  # noqa: F401  (registers mp_a / mp_b specs on import)
from . import belo  # noqa: F401  (registers belo spec if IMAP creds are set)
from . import ibkr  # noqa: F401  (registers ibkr spec if IBKR_FLEX_TOKEN is set)
from . import binance  # noqa: F401  (registers binance spec if BINANCE_API_KEY is set)
from . import wise  # noqa: F401  (registers wise spec if WISE_API_TOKEN is set)
from . import arq  # noqa: F401  (registers arq spec if IMAP/GMAIL creds are set)

__all__ = ["galicia", "mercadopago", "belo", "ibkr", "binance", "wise", "arq"]
