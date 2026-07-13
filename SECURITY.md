# Security Policy

open-finance-arg handles financial data, so security matters. It's designed to minimize risk:
it runs on your own machine, is **read-only** (a write-guard blocks state-mutating
requests), stores data in a local SQLite file, and sends nothing to third parties —
it talks only to each provider's own API and your disk.

## Reporting a vulnerability

**Please report privately — do not open a public issue.**

Use GitHub's private vulnerability reporting:
[Report a vulnerability](https://github.com/pedromarotta/open-finance-arg/security/advisories/new).

Include what you found, how to reproduce it, and the impact. You'll get an
acknowledgement, and we'll work on a fix and coordinate disclosure. Please give a
reasonable window before disclosing publicly.

## Scope — things we especially care about

- Anything that could exfiltrate credentials, tokens, cookies, or account data.
- A way to bypass the read-only write-guard (`core/guard.py`) and issue a
  state-mutating request.
- API auth bypass (reaching data endpoints without a valid `OPEN_FINANCE_ARG_API_KEYS` key
  when auth is enabled).
- A connector plugin that could be abused to exfiltrate data or run unexpected code.

## Operator hardening (self-hosters)

- Always set `OPEN_FINANCE_ARG_API_KEYS` before binding the API beyond localhost; open mode
  is for local dev only and is logged loudly.
- Put TLS (a reverse proxy) in front of the API; treat keys like passwords.
- Only install connector plugins you trust — a plugin is Python that runs in your
  process.

## Supported versions

This is a young project; security fixes land on `main` and the latest release.
