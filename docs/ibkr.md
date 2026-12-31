# Connecting IBKR

IBKR uses the **Flex Web Service** — stateless GETs authenticated by a token, no
OAuth/cookies. The connector registers automatically once `IBKR_FLEX_TOKEN` is set.

1. In IBKR **Client Portal** → *Settings → Account Settings → Flex Web Service*:
   enable it and **generate a token** → `IBKR_FLEX_TOKEN` (≈1-year life).
2. Create a **Flex Query** (*Performance & Reports → Flex Queries → Activity*)
   including the sections you want — Open Positions, Trades, Cash Transactions,
   Cash Report — and note its **Query ID** → `IBKR_QUERY_ID`. The report's date
   window is defined in the query itself, not via the API. In the Trades section,
   include **Trade ID**: without it, partial fills of one order share an ID and only
   one is kept.
3. Put both in `.env`, then:

```bash
python cli.py sync ibkr
python cli.py list          # confirm ibkr shows a recent "last ok sync"
```

The flow is read-only by nature (Flex only *generates* statements): SendRequest
returns a reference code, the connector polls until the statement is ready
(`ErrorCode 1019` = still generating; it also waits and retries on the other codes
IBKR marks as "try again shortly"), then parses positions → `Holding`s,
trades + cash transactions → `Transaction`s, and per-currency cash → `Account`s.

**History backfill (one-time).** A single Flex request is capped at 365 days, but
SendRequest accepts `fd`/`td` date overrides, so longer history is pulled as a
sequence of ≤365-day windows. To load everything back to account inception:

```bash
python scripts/ibkr_backfill.py --since 2024-01-01   # your account-open date
```

It walks oldest→newest, persisting each window's **transactions only** (positions
and cash balances are point-in-time snapshots — an old window's would clobber your
current holdings; the daily sync owns those). Idempotent: transactions dedupe by
`tradeID`/`transactionID`, so overlapping windows and re-runs never duplicate. It
respects Flex pacing (1 req/s, 10 req/min) and steps the To Date back if the latest
day's statement isn't finalized yet. Retention is ~2 years; older history needs the
XML statement import (not built).

**Scheduled daily sync.** A macOS LaunchAgent
(`~/Library/LaunchAgents/com.openfi.ibkr-sync.plist`) runs `cli.py sync ibkr` once a
day at 09:00, logging to `logs/ibkr-sync.log`. Manage it with:

```bash
launchctl bootout  gui/$(id -u)/com.openfi.ibkr-sync     # disable
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.openfi.ibkr-sync.plist  # enable
```
