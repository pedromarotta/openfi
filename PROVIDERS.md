# Provider map — channels, status, how to activate

openfi reads each provider through the *cheapest channel it exposes*. Four channels,
in preference order (see the design note at the bottom):

1. **Official API** — a documented read API with a token/key. Best.
2. **Credential replay** — replay the web/app's own read calls over a fast session
   (curl_cffi/httpx), sometimes after a browser login. The openfi core.
3. **Email** — parse the receipt/statement emails a provider sends. The answer for
   app-only, RASP-hardened providers with no web/API.
4. **On-device (accessibility)** — read the balance the app displays. Android-only;
   not built. Only for live balances the other channels can't reach.

RASP defeat (SSL-pin / PairIP / root-detection bypass) is **investigation only**, never
a shipping channel — it doesn't scale to a hosted product.

## Status

| Provider | Channel | Status | Activate with |
|---|---|---|---|
| **IBKR** | Official API (Flex) | ✅ live | `IBKR_FLEX_TOKEN` + `IBKR_QUERY_ID` |
| **Mercado Pago** (`mp_a`) | Official API (release_report) | ✅ live | `MP_A_ACCESS_TOKEN` + `MP_A_USER_ID` |
| **Galicia** | Credential replay + browser login | ✅ live | `.env` creds; `python scripts/explore.py login` |
| **Belo** | **Email** (`transaction@belo.app`) | ✅ built | `BELO_IMAP_USER` + `BELO_IMAP_PASSWORD` (Gmail app pw) |
| **Binance** | Official API (signed Spot) | ✅ built | `BINANCE_API_KEY` + `BINANCE_API_SECRET` (read-only) |
| **Wise** | Official API (personal token) | ✅ built | `WISE_API_TOKEN` |
| **ARQ / DolarApp** | **Email** (`arqfinance.com`) | ✅ built (transactions) | `ARQ_IMAP_*` or shared `GMAIL_*`. Holdings = PDF statement (Alpaca), not parsed yet. |
| Mercado Pago (`mp_b`) | Official API | ⏳ code-ready | `MP_B_ACCESS_TOKEN` + `MP_B_USER_ID` |
| **Payoneer** | Official API (OAuth2 / PSD2 `GetAccountBalance`) | 📋 mapped, not built | needs a Payoneer dev app (Client ID/Secret + OAuth redirect) **and** an active account (you have neither yet) |
| **Balanz** | Credential replay (web) or email statements | 📋 mapped, not built | no retail developer API exists; your account is **dormant** (only the 2024 apertura email). Build when it's funded/used. |
| **Takenos** | Email (Belo-style receipts) | 📋 mapped, not built | account **not verified** (only onboarding/OTP emails). Add an email parser once real receipts exist. |
| **Charles Schwab** | Official API (Trader, OAuth2) | 📋 mapped, not built | strong retail API (accounts/balances/positions) but needs a Schwab **brokerage account** + a registered developer app + OAuth. No account in inbox. Build when you have one. |
| **UBS** | Open-banking / intermediary APIs; else statements | 📋 mapped, not built | little self-serve for individuals; wealth data via e-banking/statements. No account in inbox. |
| **Revolut** | — (personal: none) | 🚫 no clean path | **Personal** Revolut has **no public API**; its emails are marketing only (no transaction receipts). Only **Revolut Business** has an API (OAuth). Personal → on-device (Android) or PDF statements. |
| **MODO** | — (gated) | 🚫 no self-serve path | MODO's API is **not open** — access is restricted to regulator-permissioned parties; it's a commercial proxy that itself aggregates the banks. No consumer connector; a **partnership** is the only real route. Inbox shows marketing only. |

## Built this run

- **Binance** — `connectors/binance/`. Signed `GET /api/v3/account` + public `/ticker/price`;
  Spot balances → crypto `Holding`s valued in USDT (stablecoins = 1; others via USDT pair,
  BTC-bridge fallback). Read-only key. Tests: `tests/test_binance_parse.py`.
- **Wise** — `connectors/wise/`. `GET /v1/profiles` → `GET /v4/profiles/{id}/balances`;
  multi-currency → fiat `Account`s. Shapes per Wise public docs — confirm on first live
  sync. Tests: `tests/test_wise_parse.py`.
- **Belo email connector** — `connectors/belo/` (email_parser + email_fetch, IMAP).
  `openfi sync belo` autonomously pulls + parses receipts. Tests: `tests/test_belo_email.py`.
- **ARQ / DolarApp email connector** — `connectors/arq/`. Transfers/payments from
  `arqfinance.com` receipts (en-US USD amounts). Shares the mailbox with Belo via the new
  shared `connectors/_email.py` IMAP helper. Tests: `tests/test_arq_email.py`. (Investment
  holdings arrive as a monthly Alpaca PDF — future work: PDF statement parsing.)
- **Shared email channel** — `connectors/_email.py` (IMAP connect + sender-filtered fetch);
  Belo and ARQ both delegate to it. Adding an email provider = a parser + thin config.

## Adding an email-channel provider (the Takenos/Balanz-when-active recipe)

1. Copy `connectors/belo/email_parser.py` → write `parse_operation_email(msg)->Transaction`
   for that sender's templates (grab real samples first).
2. Reuse the IMAP fetch (`connectors/belo/email_fetch.py`) — it's sender-parametrized via
   settings; point `*_EMAIL_SENDER` at the provider.
3. Register in the connector's `__init__` gated on the shared Gmail creds; add to
   `connectors/__init__.py`. Add offline parser tests with synthetic fixtures.

For the multi-user hosted service, swap IMAP+app-password for a **Gmail-API OAuth** driver
(same parser/op) — budget Google's restricted-scope security assessment (CASA).
