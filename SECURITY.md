# Security Policy

openfi handles financial data, so security matters. It's designed to minimize risk:
it runs on your own machine, is **read-only** (see below), stores data in a local SQLite file, and sends nothing to third parties —
it talks only to each provider's own API and your disk.

The write-guard checks every direct request: anything that isn't a plain read is refused,
except logins, known report requests and what a connector marks as a read. A POST to a path
that looks like a transfer, payment or order is refused even if a connector marks it as a
read. `<CONNECTOR>_READ_ONLY=false` switches off everything but that last check, so leave it
alone.

What runs in a browser (the Galicia login and movements, and the unfinished Belo connector)
doesn't go through the guard. A plugin is code you trust: nothing stops one from making
requests of its own.

## Reporting a vulnerability

**Please report privately — do not open a public issue.**

Use GitHub's private vulnerability reporting:
[Report a vulnerability](https://github.com/pedromarotta/openfi/security/advisories/new).

Include what you found, how to reproduce it, and the impact. You'll get an
acknowledgement, and we'll work on a fix and coordinate disclosure. Please give a
reasonable window before disclosing publicly.

## Scope — things we especially care about

- Anything that could exfiltrate credentials, tokens, cookies, or account data.
- A way to bypass the read-only write-guard (`core/guard.py`) and issue a
  state-mutating request.
- API auth bypass (reaching data endpoints without a valid `OPENFI_API_KEYS` key
  when auth is enabled).
- A connector plugin that could be abused to exfiltrate data or run unexpected code.

## Operator hardening (self-hosters)

- Without `OPENFI_API_KEYS` the API only listens on, and answers to, your own machine;
  `openfi serve` won't start on any other address until you set it.
- Put TLS (a reverse proxy) in front of the API; treat keys like passwords.
- Only install connector plugins you trust — a plugin is Python that runs in your
  process.

## Supported versions

This is a young project; security fixes land on `main` and the latest release.
