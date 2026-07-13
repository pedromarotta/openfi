"""Connector registrations.

Importing this package registers every available connector's ConnectorSpec into
core.registry.CONNECTORS. The CLI / sync layer import `connectors` first so the
registry is populated.
"""

from . import galicia  # noqa: F401  (registers the galicia spec on import)
from . import mercadopago  # noqa: F401  (registers mp_a / mp_b specs on import)
from . import belo  # noqa: F401  (registers belo spec if BELO_USER is set)
from . import ibkr  # noqa: F401  (registers ibkr spec if IBKR_FLEX_TOKEN is set)

__all__ = ["galicia", "mercadopago", "belo", "ibkr"]
