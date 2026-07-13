"""MP Account-Money (bank_report) live flow probe.

Exercises the full read-POST report flow end-to-end against the real account to
verify it returns BALANCE + OUTBOUND movements before we wire it into the
connector:

  1. GET  /v1/account/bank_report/config        (current config, if any)
  2. POST /v1/account/bank_report {begin_date,end_date}   -> generate (read export)
  3. poll GET /v1/account/bank_report/list      -> wait for a new file_name
  4. GET  /v1/account/bank_report/{file_name}   -> download CSV
  5. print CSV header + a few rows; detect balance / debit (outbound) columns

The POST generates a read-only document (moves no money) — the same read-POST
category as Galicia's GetMovimientosCuenta. Usage:

    python tools/mp_report_probe.py [a|b] [days]
"""

from __future__ import annotations

import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import httpx  # noqa: E402

from open_finance_arg.connectors.mercadopago.config import load_settings  # noqa: E402

REPORT = "bank_report"   # account money ("dinero en cuenta"): balance + all movements


def _client(s):
    return httpx.Client(
        base_url=s.base_url,
        headers={"Authorization": f"Bearer {s.access_token}", "Accept": "application/json"},
        timeout=60, follow_redirects=True,
    )


def _list_files(client) -> set[str]:
    r = client.get(f"/v1/account/{REPORT}/list")
    if r.status_code != 200:
        return set()
    data = r.json()
    items = data if isinstance(data, list) else data.get("results", data.get("response", []))
    return {it.get("file_name") for it in items if isinstance(it, dict) and it.get("file_name")}


def main(argv: list[str]) -> int:
    account_key = (argv[0] if argv else "a").lower()
    days = int(argv[1]) if len(argv) > 1 else 30
    s = load_settings(account_key)
    if not s.access_token:
        print(f"No MP_{account_key.upper()}_ACCESS_TOKEN in .env."); return 1

    client = _client(s)
    end = datetime.now(timezone.utc).replace(microsecond=0)
    begin = end - timedelta(days=days)
    iso = lambda d: d.strftime("%Y-%m-%dT%H:%M:%SZ")  # noqa: E731
    print(f"== bank_report probe acct '{account_key}'  range {iso(begin)} .. {iso(end)} ==\n")

    # 1) current config
    rc = client.get(f"/v1/account/{REPORT}/config")
    print(f"[GET  config]  {rc.status_code}  {str(rc.text)[:160]}")

    # 2) snapshot existing files, then create
    before = _list_files(client)
    rcreate = client.post(f"/v1/account/{REPORT}",
                          json={"begin_date": iso(begin), "end_date": iso(end)})
    print(f"[POST create]  {rcreate.status_code}  {str(rcreate.text)[:200]}")
    if rcreate.status_code not in (200, 201, 202):
        print("\n-> create failed. If this is a config/availability error, the account "
              "may need the report enabled, or bank_report is unavailable for this "
              "account -> fall back to portal scrape.")
        client.close(); return 2

    # 3) poll list for a new file
    file_name = None
    for attempt in range(18):  # ~90s
        time.sleep(5)
        now_files = _list_files(client)
        new = now_files - before
        print(f"  poll {attempt+1}: {len(now_files)} files ({len(new)} new)")
        if new:
            file_name = sorted(new)[-1]
            break
    if not file_name:
        print("\n-> report did not become ready within ~90s (try again / longer poll).")
        client.close(); return 3

    # 4) download
    rd = client.get(f"/v1/account/{REPORT}/{file_name}")
    print(f"\n[GET  download] {rd.status_code}  file={file_name}  bytes={len(rd.text)}")
    lines = rd.text.splitlines()
    header = lines[0] if lines else ""
    print(f"\nHEADER: {header}")
    for ln in lines[1:6]:
        print("ROW:   ", ln[:200])

    # 5) detect balance / outbound columns
    low = header.lower()
    print("\n== COVERAGE ==")
    print("  balance column?:", any(k in low for k in ("balance", "saldo")))
    print("  debit/outbound column?:", any(k in low for k in ("debit", "debito", "egreso", "withdraw")))
    print("  credit/inbound column?:", any(k in low for k in ("credit", "credito", "ingreso")))
    print(f"  total rows: {max(0, len(lines)-1)}")
    client.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
