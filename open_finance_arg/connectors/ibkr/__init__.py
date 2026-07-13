"""IBKR connector — Flex Web Service (positions, trades, cash). Read-only.

Registered only when IBKR_FLEX_TOKEN is set. The statement's date window is
defined in the Client Portal query (IBKR_QUERY_ID), not via the API.
"""

from __future__ import annotations

from open_finance_arg.core.registry import ConnectorSpec, register
from open_finance_arg.core.session import make_session

from .config import IBKRSettings, load_settings
from .operations import make_registry


def _build_session(settings: IBKRSettings):
    settings.require("flex_token", "query_id")
    return make_session(settings)


if load_settings().flex_token:
    register(ConnectorSpec(
        name="ibkr",
        load_settings=load_settings,
        build_session=_build_session,
        registry=make_registry(),
        cadence="daily",            # Flex statements are daily reports
    ))
