"""ARQ operations — transactions reconstructed from receipt emails (IMAP driver)."""

from __future__ import annotations

import json
from typing import Any

from openfi.core.errors import ConnectorError
from openfi.core.models import Transaction
from openfi.core.operations import Operation, RequestSpec
from openfi.core.session import Response

from .config import ArqSettings
from .email_parser import parse_operation_email


def parse_transactions(resp: Response) -> list[Transaction]:
    try:
        msgs = json.loads(resp.text)
    except Exception as e:
        raise ConnectorError(f"ARQ email payload was not JSON ({e}).")
    if not isinstance(msgs, list):
        raise ConnectorError("ARQ email payload must be a JSON list of messages.")
    return [t for m in msgs if isinstance(m, dict) and (t := parse_operation_email(m))]


def _no_build(params: dict[str, Any], s: ArqSettings) -> RequestSpec:  # pragma: no cover
    raise NotImplementedError("arq get_transactions is driver-based; build() is unused")


def transactions_op() -> Operation:
    from .email_fetch import fetch_raw
    return Operation(
        name="get_transactions",
        description="ARQ (DolarApp) transfers/payments reconstructed from receipt emails (IMAP).",
        build=_no_build,
        parse=parse_transactions,
        driver=fetch_raw,
    )


def make_registry() -> dict[str, Operation]:
    op = transactions_op()
    return {op.name: op}
