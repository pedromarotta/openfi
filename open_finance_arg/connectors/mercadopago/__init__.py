"""Mercado Pago connector — two personal accounts (mp_a, mp_b), read-only.

Auth is a long-lived access_token stored directly in .env (no refresh flow).
Balances replay over httpx; payments come from /v1/payments/search. Each account
registers its own ConnectorSpec so they stay isolated in storage (source = mp_a
/ mp_b).

NOTE: the balance endpoint + full wallet-movement coverage are confirmed by the
live coverage probe (tools/mp_probe.py) before the balance op is trusted; until
then only get_payments is in the live registry.
"""

from __future__ import annotations

from functools import partial

from open_finance_arg.core.registry import ConnectorSpec, register
from open_finance_arg.core.session import make_session

from .config import MPSettings, load_settings
from .reports import make_registry   # account-money report = balance + all movements


def _build_session(settings: MPSettings):
    settings.require("access_token")
    return make_session(settings)


def _spec(account_key: str) -> ConnectorSpec:
    return ConnectorSpec(
        name=f"mp_{account_key}",
        load_settings=partial(load_settings, account_key),
        build_session=_build_session,
        registry=make_registry(account_key),
        cadence="15min",
    )


# Register only accounts that have a token configured, so unconfigured accounts
# don't error on every sync. Add MP_B_ACCESS_TOKEN to .env to enable mp_b.
for _k in ("a", "b"):
    if load_settings(_k).access_token:
        register(_spec(_k))
