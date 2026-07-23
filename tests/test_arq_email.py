"""ARQ email-parser tests — offline, synthetic fixtures (en-US USD amounts)."""

import json

import pytest

from openfi.connectors.arq.email_parser import parse_operation_email
from openfi.connectors.arq.operations import parse_transactions
from openfi.core.session import Response


def _msg(subject, body="", mid="<a@arq>", date="2026-06-08T17:10:51+00:00"):
    return {"subject": subject, "htmlBody": f"<p>{body}</p>", "id": mid, "date": date}


def test_sent_is_debit_with_counterparty_and_usnum():
    t = parse_operation_email(_msg(
        "You sent 2,497 USD to Pedro Marotta",
        "You've set up a transfer to Pedro Marotta. We've debited 2500 USDc."))
    assert t is not None
    assert t.amount == pytest.approx(-2497.0)      # en-US: 2,497 -> 2497, not 2.497
    assert t.currency == "USD"
    assert t.description == "Pedro Marotta"
    assert t.source == "arq" and t.external_id == "arq:<a@arq>"
    assert t.date.startswith("2026-")


def test_received_is_credit():
    t = parse_operation_email(_msg("You received 100 USD from ACME Corp"))
    assert t.amount == pytest.approx(100.0)
    assert t.description == "ACME Corp"


def test_small_integer_amount():
    t = parse_operation_email(_msg("You sent 8 USD to Pedro Marotta"))
    assert t.amount == pytest.approx(-8.0)


@pytest.mark.parametrize("subject", [
    "Invite friends and earn $40 USDc per invitee",
    "Move your investments to ARQ",
    "Account statement for June",
    "Welcome to ARQ. Start experiencing modern finance for the global era.",
])
def test_marketing_and_statements_are_ignored(subject):
    assert parse_operation_email(_msg(subject)) is None


def test_parse_transactions_over_json_list():
    payload = [
        {"subject": "You sent 1,095 USD to Pedro Marotta", "id": "<x@arq>",
         "date": "2026-06-03T18:54:24+00:00", "htmlBody": "<p>debited 1098 USDc</p>"},
        {"subject": "Move your investments to ARQ", "htmlBody": "<p>promo</p>"},
    ]
    txns = parse_transactions(Response(200, {}, json.dumps(payload), "driver://"))
    assert len(txns) == 1 and txns[0].amount == pytest.approx(-1095.0)
