"""Belo email-parser tests — offline, synthetic fixtures (no personal data).

Each fixture mirrors a real transaction@belo.app template; values are invented.
Locks the ledger-reconstruction contract for the email channel (the viable path
for Belo, which is app-only + RASP-hardened — see memory belo-native-app-only).
"""

import pytest

from openfi.connectors.belo.email_parser import parse_operation_email

_LINK = '<a href="https://api.belo.app/dynamic-link/?route=activity-detail%2F{id}">Ver comprobante</a>'


def _msg(subject, title, sentence, op_id="100"):
    html = (f"<p>{title}</p><p>{sentence}</p>" + _LINK.format(id=op_id) +
            "<p>Si no reconocés esta operación</p>")
    return {"subject": subject, "htmlBody": html, "id": "gmailabc"}


CASES = [
    # (subject, title, sentence, expect: kind, amount, currency)
    ("Aviso de operación - 18/07/2026 22:50:52", "Compra exitosa",
     "Hiciste una compra de $104.060 en MERPAGO*ACME 😎💳", "purchase", -104060.0, "ARS"),
    ("Aviso de operación - 17/07/2026 16:29:10", "Compra exitosa",
     "Hiciste una compra de 61,8 USDT en DUFRY 😎💳", "purchase", -61.8, "USDT"),
    ("Envio exitoso! - 06/07/2026 18:39:30", "Envio exitoso",
     "Enviaste $88.889 a Alguien Apellido ✅📤", "send", -88889.0, "ARS"),
    ("Retiraste exitosamente USDC - 09/07/2026 12:05:00", "Retiro exitoso",
     "Retiraste 2500 USDC a 0xabc123 ✅📤", "withdrawal", -2500.0, "USDC"),
    ("Aviso de operación - 24/06/2026 12:08:21", "Depósito exitoso",
     "Tu cuenta de belo recibió un depósito de $39.000 💰", "deposit", 39000.0, "ARS"),
    ("Aviso de operación - 11/07/2026 01:11:12", "Aviso",
     "Tu cuenta de belo recibió una transferencia de 7 USDT de Otra Persona 😎↘️",
     "received", 7.0, "USDT"),
    ("Recibiste una transferencia en dólares 💵 - 25/06/2026 10:30:43",
     "Recibiste una transferencia en dólares",
     "Se acreditó con éxito 7143,37 USDC en tu cuenta.", "received", 7143.37, "USDC"),
    ("Recibiste un reembolso - 17/07/2026 04:38:10", "Recibiste un reembolso",
     "Recibiste un reembolso de 3,79 USDT por tu compra en UBER 📥", "refund", 3.79, "USDT"),
]


@pytest.mark.parametrize("subject,title,sentence,kind,amount,currency", CASES)
def test_parse_operation_email(subject, title, sentence, kind, amount, currency):
    txn = parse_operation_email(_msg(subject, title, sentence, op_id="42"))
    assert txn is not None
    assert txn.raw["kind"] == kind
    assert txn.amount == pytest.approx(amount)
    assert txn.currency == currency
    assert txn.source == "belo"
    assert txn.external_id == "belo:42"       # stable id from the comprobante link
    assert txn.date.startswith("20")          # ISO date parsed from subject


def test_amount_sign_directions():
    debit = parse_operation_email(_msg("x - 1/1/2026 0:0:0", "Compra exitosa",
                                       "Hiciste una compra de $1.000 en TIENDA"))
    credit = parse_operation_email(_msg("x - 1/1/2026 0:0:0", "Depósito exitoso",
                                        "recibió un depósito de $1.000"))
    assert debit.amount < 0 < credit.amount


def test_dedupe_id_falls_back_to_none_without_link():
    msg = {"subject": "Aviso de operación - 1/1/2026 0:0:0",
           "htmlBody": "<p>Compra exitosa</p><p>Hiciste una compra de $500 en X</p>"}
    txn = parse_operation_email(msg)
    assert txn.external_id is None            # orchestrator will hash-dedupe instead


def test_non_operation_email_returns_none():
    assert parse_operation_email({"subject": "Newsletter", "htmlBody": "<p>Hola!</p>"}) is None


def test_parse_transactions_maps_json_list_and_skips_noise():
    import json

    from openfi.connectors.belo.operations import parse_transactions
    from openfi.core.session import Response

    payload = [
        {"subject": "Aviso de operación - 1/1/2026 0:0:0", "htmlBody":
         "<p>Compra exitosa</p><p>Hiciste una compra de $1.000 en X</p>"},
        {"subject": "Newsletter", "htmlBody": "<p>promo</p>"},   # not an operation
    ]
    txns = parse_transactions(Response(200, {}, json.dumps(payload), "driver://"))
    assert len(txns) == 1 and txns[0].amount == pytest.approx(-1000.0)
