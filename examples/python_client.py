#!/usr/bin/env python3
"""Minimal open-finance-arg API client — standard library only, no dependencies.

Point it at a running `open-finance-arg serve` and it prints a quick net-worth overview.
Copy the `OpenFinanceArgClient` class into your own app as a starting point.

    export OPEN_FINANCE_ARG_URL=http://127.0.0.1:8000
    export OPEN_FINANCE_ARG_KEY=your-api-key           # omit if the server is in open mode
    python examples/python_client.py
"""

from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request


class OpenFinanceArgClient:
    def __init__(self, base_url: str, api_key: str | None = None):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key

    def _get(self, path: str, **params) -> object:
        qs = urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
        url = f"{self.base_url}{path}" + (f"?{qs}" if qs else "")
        req = urllib.request.Request(url)
        if self.api_key:
            req.add_header("X-API-Key", self.api_key)
        with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310 (trusted host)
            return json.load(resp)

    # --- endpoints -------------------------------------------------------
    def health(self) -> dict:
        return self._get("/health")

    def summary(self) -> dict:
        return self._get("/summary")

    def accounts(self, source=None, account_type=None) -> list:
        return self._get("/accounts", source=source, account_type=account_type)

    def transactions(self, **filters) -> dict:
        """filters: source, account_id, currency, since, until, limit, offset."""
        return self._get("/transactions", **filters)

    def holdings(self, source=None) -> list:
        return self._get("/holdings", source=source)


def main() -> None:
    client = OpenFinanceArgClient(
        base_url=os.getenv("OPEN_FINANCE_ARG_URL", "http://127.0.0.1:8000"),
        api_key=os.getenv("OPEN_FINANCE_ARG_KEY") or None,
    )

    print("health:", client.health())

    s = client.summary()
    print("\n=== Cash by currency ===")
    for ccy, amt in sorted(s["cash_by_currency"].items()):
        print(f"  {ccy or '?':<5} {amt:,.2f}")
    print("=== Holdings value by currency ===")
    for ccy, amt in sorted(s["holdings_value_by_currency"].items()):
        print(f"  {ccy or '?':<5} {amt:,.2f}")

    print("\n=== Accounts ===")
    for a in client.accounts():
        bal = "" if a["balance"] is None else f"{a['balance']:,.2f} {a['currency']}"
        print(f"  [{a['source']}] {a['kind']:<20} {bal}")

    txns = client.transactions(limit=5)
    print(f"\n=== Latest transactions ({txns['total']} total) ===")
    for t in txns["items"]:
        print(f"  {t['date']}  {t['amount']:>12,.2f} {t['currency']:<4} {t['description'][:40]}")


if __name__ == "__main__":
    main()
