"""Made-up data for `openfi demo`: invented sources, accounts and tickers.

Nothing here comes from a real account. It goes through the same persist() a sync
uses, and every transaction has a fixed id, so loading it twice adds nothing.
"""

from __future__ import annotations

from openfi.core.models import Account, Holding, Transaction
from openfi.sync.orchestrator import persist


def _txns(account_id: str, currency: str, rows: list[tuple[str, str, float]]) -> list[Transaction]:
    return [
        Transaction(date=date, description=description, amount=amount, currency=currency,
                    account_id=account_id, external_id=f"{account_id}-{n}")
        for n, (date, description, amount) in enumerate(rows, 1)
    ]


def _batches() -> dict[str, list]:
    return {
        "demo_bank": [
            Account(id="demo-ars", kind="Savings", currency="ARS", number="demo-ars",
                    balance=842_300.50),
            Account(id="demo-usd", kind="Savings", currency="USD", number="demo-usd",
                    balance=1_250.00),
            *_txns("demo-ars", "ARS", [
                ("2026-01-02", "Salary", 950_000.00),
                ("2026-01-03", "Rent", -380_000.00),
                ("2026-01-05", "Supermarket", -64_210.30),
                ("2026-01-09", "Electricity bill", -28_450.00),
                ("2026-01-14", "Pharmacy", -12_900.00),
                ("2026-01-20", "Internet", -21_500.00),
            ]),
            *_txns("demo-usd", "USD", [
                ("2026-01-06", "Freelance invoice", 400.00),
                ("2026-01-15", "To broker", -300.00),
            ]),
        ],
        "demo_wallet": [
            Account(id="demo-wallet", kind="wallet", currency="ARS", number="demo-wallet",
                    balance=56_780.25, account_type="wallet"),
            *_txns("demo-wallet", "ARS", [
                ("2026-01-04", "Coffee", -4_200.00),
                ("2026-01-08", "Bus card", -10_000.00),
                ("2026-01-12", "Split dinner", 18_500.00),
                ("2026-01-18", "Bookshop", -23_900.00),
            ]),
        ],
        "demo_broker": [
            Account(id="demo-broker", kind="brokerage", currency="USD", number="demo-broker",
                    balance=310.40, account_type="investment"),
            *_txns("demo-broker", "USD", [
                ("2026-01-15", "From bank", 300.00),
                ("2026-01-16", "BUY FAKE1", -240.00),
                ("2026-01-22", "Dividend FAKE2", 6.75),
            ]),
            *(Holding(source="demo_broker", account_id="demo-broker", symbol=symbol,
                      quantity=quantity, asset_class=asset_class, currency="USD",
                      market_price=price, market_value=quantity * price, as_of="2026-01-22")
              for symbol, asset_class, quantity, price in (
                  ("FAKE1", "equity", 12, 60.00),
                  ("FAKE2", "equity", 30, 22.50),
                  ("FAKE3", "bond", 500, 0.98),
              )),
        ],
    }


def load(conn) -> None:
    """Put the demo data in `conn`. Safe to run again: it adds nothing."""
    for source, models in _batches().items():
        persist(conn, source, [models])
