"""openfi — a local, read-only, multi-connector finance aggregator + service.

This top-level package is the **stable public SDK** third-party connector authors
import. Everything a connector needs is re-exported here, so a plugin only ever
does::

    from openfi import (
        ConnectorSpec, Operation, RequestSpec, BaseSettings,
        Account, Transaction, Holding, register, make_session,
    )

and never reaches into the internal `core.*` layout (which may move). A connector
package advertises itself for discovery with a `openfi.connectors` entry point
(see `openfi.bootstrap`); the bundled connectors register the same way in-process.

The service side (REST API, CLI) lives under `openfi.api` / `openfi.cli` and is not
needed to write a connector.
"""

from __future__ import annotations

from openfi.core.config import BaseSettings
from openfi.core.errors import (
    AuthError,
    BlockedError,
    ConnectorError,
    WriteGuardError,
)
from openfi.core.models import (
    Account,
    AuthState,
    Holding,
    HoldingsSnapshot,
    MovementsPage,
    Transaction,
)
from openfi.core.operations import Operation, RequestSpec, fetch_raw, run
from openfi.core.registry import (
    CONNECTORS,
    ConnectorSpec,
    enabled_connectors,
    register,
    staleness_limits,
)
from openfi.core.session import Response, Session, make_session

__version__ = "0.2.0"

__all__ = [
    "__version__",
    # settings
    "BaseSettings",
    # models
    "Account",
    "Transaction",
    "Holding",
    "HoldingsSnapshot",
    "MovementsPage",
    "AuthState",
    # operation machinery
    "Operation",
    "RequestSpec",
    "run",
    "fetch_raw",
    # session
    "Session",
    "Response",
    "make_session",
    # registry
    "ConnectorSpec",
    "register",
    "CONNECTORS",
    "enabled_connectors",
    "staleness_limits",
    # errors
    "ConnectorError",
    "AuthError",
    "BlockedError",
    "WriteGuardError",
]
