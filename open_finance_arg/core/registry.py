"""Connector registry — the surface sync/dashboard/poll enumerate.

Each connector registers a `ConnectorSpec` describing how to load its settings,
build its (optionally authenticated) Session, its read-only Operations, its
polling cadence, and — for browser-transport ops — a driver callable. Adding a
connector is a `register(spec)` call, and enabling it is config
(`OPEN_FINANCE_ARG_ENABLED=galicia,mp_a,...`), not code.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, Callable

from .config import BaseSettings

# cadence label -> seconds
CADENCE_SECONDS = {
    "15min": 900,
    "hourly": 3600,
    "daily": 86_400,
    "manual": 7 * 86_400,   # manual connectors: a soft 7-day freshness SLA
}


@dataclass
class ConnectorSpec:
    name: str
    load_settings: Callable[[], BaseSettings]
    # build a Session for curl/api ops; may return None for browser-only connectors
    build_session: Callable[[BaseSettings], Any | None]
    registry: dict[str, Any]                       # name -> Operation
    cadence: str = "manual"                        # "15min" | "hourly" | "daily" | "manual"
    enabled: bool = True
    # driver for browser-transport ops: (settings, op, params) -> raw response text
    browser_runner: Callable[..., str] | None = None
    staleness_limit: int | None = None             # seconds; default = 2x cadence

    def staleness_seconds(self) -> int:
        if self.staleness_limit is not None:
            return self.staleness_limit
        base = CADENCE_SECONDS.get(self.cadence, CADENCE_SECONDS["manual"])
        # manual connectors use their SLA directly; others get 2x cadence headroom.
        return base if self.cadence == "manual" else base * 2


CONNECTORS: dict[str, ConnectorSpec] = {}


def register(spec: ConnectorSpec) -> None:
    CONNECTORS[spec.name] = spec


def enabled_connectors() -> dict[str, ConnectorSpec]:
    """Connectors enabled both by their spec and (if set) the OPEN_FINANCE_ARG_ENABLED env
    allowlist. With OPEN_FINANCE_ARG_ENABLED unset, all spec-enabled connectors are active."""
    allow = {s.strip() for s in os.getenv("OPEN_FINANCE_ARG_ENABLED", "").split(",") if s.strip()}
    return {
        name: spec for name, spec in CONNECTORS.items()
        if spec.enabled and (not allow or name in allow)
    }


def staleness_limits() -> dict[str, int]:
    return {name: spec.staleness_seconds() for name, spec in CONNECTORS.items()}
