# openfi

[![CI](https://github.com/pedromarotta/openfi/actions/workflows/ci.yml/badge.svg)](https://github.com/pedromarotta/openfi/actions/workflows/ci.yml)

All my money in one SQLite file.

My accounts are spread across an Argentine bank, Mercado Pago, a broker and a crypto wallet, and none of them talk to each other. openfi pulls balances, transactions and holdings from each one into a single file on my computer, and serves them over a small API so I can build on top.

It only reads. Anything that looks like a transfer or a payment is blocked before it leaves your machine, and your data never goes anywhere except your disk.

```bash
openfi sync             # pull everything into finance.db
openfi status           # what's gone stale
openfi serve            # API on http://127.0.0.1:8000, docs at /docs
openfi new-connector x  # start a connector for your own bank
```

## Install

```bash
git clone https://github.com/pedromarotta/openfi && cd openfi
python3 -m venv .venv && source .venv/bin/activate   # Python 3.11+
pip install -e ".[api]"
cp .env.example .env    # add the accounts you use
```

Galicia and Belo need a real browser to log in:

```bash
pip install -e ".[fallback]" && playwright install chromium
```

## What it connects to

| Connector | Gets | State |
|---|---|---|
| Mercado Pago | Balance and movements in pesos | Works. There's no way to read the USD balance |
| Banco Galicia | Balances and movements | Balances work. Movements go through a browser, so they're slower |
| Interactive Brokers | Holdings, trades, cash | Tested with saved responses. [Setup](docs/ibkr.md) |
| Belo | Crypto holdings | Experimental. I had to guess the response format |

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

Without `OPENFI_API_KEYS` there's no login at all, so only do that on your own machine. There's a Python client and a one-page dashboard in [`examples/`](examples/).

## Tests

```bash
pip install -e ".[dev]"
pytest -q
```

They run offline against saved responses with the personal data removed. How it's built is in [docs/architecture.md](docs/architecture.md).

MIT licensed. Found a security problem? See [SECURITY.md](SECURITY.md).
