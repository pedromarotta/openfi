"""Wise parse tests — offline, against a documented-shape balances payload."""

import json

import pytest

from openfi.connectors.wise.operations import parse_accounts
from openfi.core.session import Response

_PAYLOAD = {
    "balances": [
        {"profile": 111, "profile_type": "personal", "id": 9001, "currency": "USD",
         "type": "STANDARD", "amount": {"value": 1234.56, "currency": "USD"}},
        {"profile": 111, "profile_type": "personal", "id": 9002, "currency": "EUR",
         "type": "STANDARD", "amount": {"value": 0.0, "currency": "EUR"}},
        {"profile": 222, "profile_type": "business", "id": 9003, "currency": "ARS",
         "type": "STANDARD", "amount": 5000},                       # flat-number amount
    ]
}


def _resp():
    return Response(200, {}, json.dumps(_PAYLOAD), "driver://")


def test_parses_one_account_per_profile_currency():
    accts = {a.id: a for a in parse_accounts(_resp())}
    assert set(accts) == {"111:USD", "111:EUR", "222:ARS"}
    assert accts["111:USD"].balance == pytest.approx(1234.56)
    assert accts["111:USD"].currency == "USD"
    assert accts["111:USD"].source == "wise" and accts["111:USD"].account_type == "fiat"


def test_handles_flat_number_amount():
    ars = next(a for a in parse_accounts(_resp()) if a.currency == "ARS")
    assert ars.balance == pytest.approx(5000.0)


def test_skips_entries_without_currency():
    r = Response(200, {}, json.dumps({"balances": [{"profile": 1, "id": 1}]}), "x")
    assert parse_accounts(r) == []
