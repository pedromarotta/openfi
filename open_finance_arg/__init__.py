"""open-finance-arg — a local, read-only, multi-connector finance aggregator + service.

This top-level package is the **stable public SDK** third-party connector authors
import. Everything a connector needs is re-exported here, so a plugin only ever
does::

    from open_finance_arg import (
        ConnectorSpec, Operation, RequestSpec, BaseSettings,
        Account, Transaction, Holding, register, make_session,
    )

and never reaches into the internal `core.*` layout (which may move). A connector
package advertises itself for discovery with a `open_finance_arg.connectors` entry point
(see `open_finance_arg.bootstrap`); the bundled connectors register the same way in-process.

The service side (REST API, CLI) lives under `open_finance_arg.api` / `open_finance_arg.cli` and is not
needed to write a connector.
"""

from __future__ import annotations

from open_finance_arg.core.config import BaseSettings
from open_finance_arg.core.errors import (
    AuthError,
    BlockedError,
    ConnectorError,
    WriteGuardError,
)
from open_finance_arg.core.models import (
    Account,
    AuthState,
    Holding,
    MovementsPage,
    Transaction,
)
from open_finance_arg.core.operations import Operation, RequestSpec, fetch_raw, run
from open_finance_arg.core.registry import (
    CONNECTORS,
    ConnectorSpec,
    enabled_connectors,
    register,
    staleness_limits,
)
from open_finance_arg.core.session import Response, Session, make_session

__version__ = "0.2.0"

__all__ = [
    "__version__",
    # settings
    "BaseSettings",
    # models
    "Account",
    "Transaction",
    "Holding",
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
