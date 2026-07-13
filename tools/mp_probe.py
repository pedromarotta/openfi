"""Mercado Pago coverage probe — run BEFORE locking the balance/coverage parser.

Read-only. With your token in .env, this hits the endpoints that matter and
reports exactly what's readable for a PERSONAL account:
  - who you are (/users/me)
  - payments/search coverage: money you SENT vs RECEIVED vs internal credits,
    broken down by operation_type/status (does it show more than cobros?)
  - which balance endpoint actually returns your balance
  - whether the account-money report is reachable (generation needs a POST)

It issues only GETs (no money movement, no report generation). Usage:

    python tools/mp_probe.py [a|b]

Reports a COVERAGE SUMMARY you review before we finalize the parser.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx  # noqa: E402

from open_finance_arg.connectors.mercadopago.config import load_settings  # noqa: E402


def _get(client, path, **params):
    try:
        r = client.get(path, params=params or None)
        return r.status_code, (r.json() if "json" in r.headers.get("content-type", "") else r.text)
    except Exception as e:
        return None, f"{type(e).__name__}: {e}"


def _keys(body):
    if isinstance(body, dict):
        return list(body.keys())
    return type(body).__name__


def main(argv: list[str]) -> int:
    account_key = (argv[0] if argv else "a").lower()
    s = load_settings(account_key)
    if not s.access_token:
        print(f"No MP_{account_key.upper()}_ACCESS_TOKEN in .env — add it and re-run.")
        return 1

    client = httpx.Client(
        base_url=s.base_url,
        headers={"Authorization": f"Bearer {s.access_token}", "Accept": "application/json"},
        timeout=30, follow_redirects=True,
    )
    print(f"== MP coverage probe: account '{account_key}' ==\n")

    # 1) Who am I
    st, me = _get(client, "/users/me")
    my_id = str(me.get("id")) if isinstance(me, dict) else ""
    print(f"[/users/me] {st}  id={my_id} "
          f"nick={me.get('nickname') if isinstance(me, dict) else ''} "
          f"site={me.get('site_id') if isinstance(me, dict) else ''}")

    # 2) Payments search coverage
    st, pay = _get(client, "/v1/payments/search", sort="date_created", criteria="desc", limit=50)
    print(f"\n[/v1/payments/search] {st}")
    if isinstance(pay, dict):
        results = pay.get("results") or []
        paging = pay.get("paging") or {}
        sent = sum(1 for p in results if str((p.get("payer") or {}).get("id") or "") == my_id)
        recv = sum(1 for p in results if str(p.get("collector_id") or "") == my_id)
        neither = len(results) - sent - recv
        print(f"  total={paging.get('total')}  page_results={len(results)}")
        print(f"  money SENT (payer==me): {sent}")
        print(f"  money RECEIVED (collector==me): {recv}")
        print(f"  neither side (internal/other): {neither}")
        print(f"  operation_type: {dict(Counter(p.get('operation_type') for p in results))}")
        print(f"  status:         {dict(Counter(p.get('status') for p in results))}")
    else:
        print(f"  body: {str(pay)[:200]}")

    # 3) Balance endpoint candidates
    print("\n[balance candidates]")
    for path in (
        "/v1/account/balance",
        f"/users/{my_id}/mercadopago_account/balance" if my_id else "/users/0/mercadopago_account/balance",
    ):
        st, body = _get(client, path)
        print(f"  {st}  {path}  -> {_keys(body)}")

    # 4) Account-money report reachability (GET only; generation needs a POST)
    print("\n[account-money report]")
    for path in ("/v1/account/bank_report/config", "/v1/account/bank_report"):
        st, body = _get(client, path)
        print(f"  GET {st}  {path}  -> {_keys(body)}")
    print("  NOTE: report generation is a POST (write-ish) — NOT triggered by this probe.")

    print("\n== COVERAGE SUMMARY ==")
    print("Review: does payments/search include money you SENT and internal credits,")
    print("or only cobros? Which balance endpoint returned your balance (keys above)?")
    print("Is the account-money report readable via GET, or does it require generation?")
    client.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
