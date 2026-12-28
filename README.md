# openfi

[![CI](https://github.com/pedromarotta/openfi/actions/workflows/ci.yml/badge.svg)](https://github.com/pedromarotta/openfi/actions/workflows/ci.yml)

All my money in one SQLite file.

My accounts are spread across an Argentine bank, Mercado Pago, a broker and a crypto wallet, and none of them talk to each other. openfi pulls balances, transactions and holdings from each one into a single file on my computer, and serves them over a small API so I can build on top.

It only reads. A guard refuses direct requests that aren't reads, logins or report requests, and your data never goes anywhere except your disk. What runs in a browser (the Galicia login and movements) doesn't go through the guard; [SECURITY.md](SECURITY.md) has the details.

```bash
openfi sync             # pull everything into finance.db
openfi status           # what's gone stale
openfi serve            # dashboard and API on http://127.0.0.1:8000, docs at /docs
openfi new-connector x  # start a connector for your own bank
```

## Try it

No account needed:

```bash
git clone https://github.com/pedromarotta/openfi && cd openfi
python3.11 -m venv .venv    # 3.11 or newer
source .venv/bin/activate
pip install -e ".[api]"
openfi demo
```

```
Made-up data, stored in ./demo.db

Cash
  ARS     899,080.75
  USD       1,560.40
Holdings
  USD       1,885.00
Accounts
  demo_bank    Savings    ARS     842,300.50
  demo_bank    Savings    USD       1,250.00
  demo_broker  brokerage  USD         310.40
  demo_wallet  wallet     ARS      56,780.25
Last transactions
  2026-01-22  demo_broker  Dividend FAKE2     USD         6.75
  2026-01-20  demo_bank    Internet           ARS   -21,500.00
  2026-01-18  demo_wallet  Bookshop           ARS   -23,900.00
  2026-01-16  demo_broker  BUY FAKE1          USD      -240.00
  2026-01-15  demo_broker  From bank          USD       300.00

Dashboard on http://127.0.0.1:8000  (Ctrl+C to stop)
```

That data is made up. It lives in its own `demo.db`, and this is the dashboard it serves:

![The dashboard with the demo data: cash and holdings by currency, accounts, holdings and latest transactions](docs/dashboard.png)

## Install

```bash
git clone https://github.com/pedromarotta/openfi && cd openfi
python3.11 -m venv .venv    # 3.11 or newer
source .venv/bin/activate
pip install -e ".[api]"
cp .env.example .env    # add the accounts you use
```

Run `openfi` from that folder: `.env` and `finance.db` are looked up where you run it.

Galicia needs a real browser to log in:

```bash
pip install -e ".[fallback]" && playwright install chromium
```

## What it connects to

| Connector | Gets | State |
|---|---|---|
| Mercado Pago | Balance and movements in pesos | Works. There's no way to read the USD balance |
| Banco Galicia | Balances and movements | Balances work. Movements go through a browser, so they're slower. The first sync opens a browser to log in, and that login hasn't been rechecked against the live site since it was changed: only stubbed tests were run |
| Interactive Brokers | Holdings, trades, cash | Tested with saved responses. [Setup](docs/ibkr.md) |
| Belo | Crypto holdings | Doesn't work yet. Belo only has a phone app, so there's no page to read |

A connector only turns on when its credentials are in `.env`.

## Add your bank

```bash
openfi new-connector acme
pip install -e ./openfi_acme
```

You fill in two functions: one builds the request, the other reads the response. It's a separate package, so you don't need to fork this repo. [CONNECTORS.md](CONNECTORS.md) explains the rest, and I'm happy to list yours here.

## The API

| method & path | returns |
|---|---|
| `GET /health` | liveness, version, connector count, auth mode (public) |
| `GET /connectors` | each connector's cadence + freshness |
| `GET /status` | per-connector staleness rows |
| `GET /accounts` | accounts (`?source=`, `?account_type=`) |
| `GET /transactions` | transactions, paged (`?source=&account_id=&currency=&since=&until=&limit=&offset=`) |
| `GET /holdings` | holdings / positions (`?source=`) |
| `GET /summary` | cash by currency, holdings value by currency, counts |
| `GET /syncs` | recent sync runs (`?source=&limit=`) |
| `POST /sync` | trigger a sync (`?connector=` repeatable); runs in the threadpool |

```bash
export OPENFI_API_KEYS="pick-a-key"
openfi serve
curl -H "X-API-Key: pick-a-key" "http://127.0.0.1:8000/transactions?currency=USD&limit=20"
```

Without `OPENFI_API_KEYS` there's no login, so it only listens on, and answers to, your own machine. The dashboard is at `/` and asks for the key if you set one. There's a Python client in [`examples/`](examples/).

## Tests

```bash
pip install -e ".[dev]"
pytest -q
```

They run offline against saved responses with the personal data removed. How it's built is in [docs/architecture.md](docs/architecture.md).

MIT licensed. Found a security problem? See [SECURITY.md](SECURITY.md).
