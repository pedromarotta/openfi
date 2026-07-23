# openfi — onboarding / handoff

Local, read-only, multi-connector personal-finance aggregator for Argentina.
Goal: a **hosted paid service** where users read balances/transactions across their
fintech apps. NOT open-source yet (earlier "community project" framing is on hold
until the service exists).

## Read these first
- `PROVIDERS.md` — the channel map: which provider uses which channel, what's built
  vs mapped vs no-channel, and how to activate each. **Start here.**
- `CONNECTORS.md` — how to write a connector (ConnectorSpec + pure build/parse ops).
- `README` / `.env.example` — all connectors and their env vars.

## Channel strategy (first principles)
Read each provider through the cheapest channel it exposes, in this order:
1. **Official API** (token/key) — best. e.g. IBKR, Mercado Pago, Binance, Wise.
2. **Credential replay** — replay the web/app's own read calls (curl_cffi/httpx),
   sometimes after a browser (Playwright) login. e.g. Galicia. Also the path for
   Revolut/Balanz once accounts are active.
3. **Email** — parse receipt/statement emails for app-only, hardened providers with
   no web/API. e.g. Belo, ARQ. NOTE: email yields **transactions, not balances**
   (a multi-currency auto-converting wallet's balance can't be reconstructed from
   transaction emails).
4. **On-device (Android accessibility)** — live balance for the app-only tail;
   Android-only, not built.
5. **Aggregators (Belvo LatAm / Plaid US)** — the scalable channel for the bank/broker
   tail (Schwab, UBS, banks) — one integration covers many. Not built.
RASP defeat (SSL-pin/PairIP/root bypass) is investigation-only, never shipped.

## Connector status (2026-07)
- **Live:** `ibkr`, `mp_a` (Mercado Pago), `galicia`
- **Built, needs creds:** `belo` + `arq` (Gmail App Password, IMAP), `binance`
  (read-only API key), `wise` (token), `mp_b`
- **Built but UNVERIFIED against live API:** `binance`, `wise` — offline tests only;
  confirm shapes on first real sync (Wise `/v4/balances` shape is a documented guess).
- **Verified against real data:** `belo` (18/18 real emails), `arq` (real emails).
- **Mapped, not built:** Payoneer (OAuth/PSD2 API), Balanz (web replay; account
  dormant), Takenos (email when active), Schwab (retail OAuth API; no account),
  UBS (e-banking; no account), Revolut (web-app replay; ACTIVE account — buildable),
  MODO (no channel — it's a rail over your banks; connect the banks via Belvo).

## Setup on a new machine
1. `git clone https://github.com/pedromarotta/openfi && cd openfi`
   `git checkout connectors-expansion`  (this branch has all the recent work)
2. `python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt`
3. For Galicia/Belo browser flows: `pip install playwright && playwright install chromium`
4. **Bring `.env` yourself** — it's gitignored (holds real creds) and does NOT travel via
   git. Copy it securely from the old machine, or recreate from `.env.example`.
5. Local state that also does NOT travel (recreate on the new machine):
   - `finance.db` (the SQLite store) — rebuilt by running syncs.
   - `galicia.storage.json` — re-mint via `python scripts/explore.py login`.
   - Gmail App Password for `belo`/`arq` (Google Account > Security > App passwords).
6. Verify: `python -m pytest -q` (should pass) and `ruff check .`.
7. `python cli.py list` / `python cli.py sync <name>` / `python cli.py serve`.

## Suggested next steps
1. Add a Gmail App Password → `sync belo` + `sync arq` (both land immediately).
2. Add a Binance read-only key → `sync binance`; **verify the live response** matches
   the parser (first live confirmation).
3. Add a Wise token → `sync wise`; **confirm the `/v4/balances` shape** live.
4. Build **Revolut** via web-app credential replay (Galicia-style browser login →
   replay balance calls) — account is active, real balances available.
5. Scope a **Belvo** integration to cover the AR bank/fintech + MODO-underlying tail
   in one connector.
6. `arq` investment **holdings** come only as a monthly Alpaca PDF attachment — add a
   PDF-statement parser for those (transactions already work).
7. Reconcile models so email-sourced providers are labeled "transactions-only" in the
   API/portfolio output (they carry no balance).

## Gotchas
- Galicia session cookies expire ~weekly → sync errors `CerrarSesion`; re-run the
  Playwright login. `openfi status` now flags `needs_login` on auth errors.
- Bundled connector discovery is an **explicit import list** in
  `openfi/connectors/__init__.py` — add new bundled connectors there.
- `tools/` + `scripts/` are excluded from `ruff` (exploratory probes).
