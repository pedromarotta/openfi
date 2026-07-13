# Contributing to open-finance-arg

Thanks for helping! The most valuable contribution is usually a **new connector**
— teaching open-finance-arg to read another bank, wallet, broker, or exchange. This guide
covers that path and everything else.

By contributing you agree your work is licensed under the project's [MIT license](LICENSE),
and that you follow the [Code of Conduct](CODE_OF_CONDUCT.md).

## Ground rules (non-negotiable)

open-finance-arg is a **read-only** finance tool that runs on the user's own machine.

- **Never** commit secrets, tokens, real balances, or account numbers — not in
  code, tests, fixtures, or logs. Fixtures must be redacted or synthetic
  (`tools/redact_response.py` helps). CI and review will look for this.
- Connectors must be **read-only**: no state-mutating requests. The write-guard
  (`core/guard.py`) blocks anything that looks like it moves money; don't try to
  work around it.
- No telemetry, no phoning home. open-finance-arg talks only to each provider's own API and
  the local disk.

## Dev setup

```bash
git clone https://github.com/pedromarotta/open-finance-arg && cd open-finance-arg
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"          # core + API + pytest + ruff
pytest -q                        # 70+ offline tests, no network/credentials needed
ruff check .
```

## Adding a connector

You have two paths — both use the same SDK and contract (full reference in
[CONNECTORS.md](CONNECTORS.md)).

### Path A — a plugin (no PR needed, ship on your own)

Best if it's niche, private, or you just want it live now:

```bash
open-finance-arg new-connector acme         # scaffolds ./open_finance_arg_acme/ (an installable package)
# implement build_*/parse_* in open_finance_arg_acme/open_finance_arg_acme/operations.py
pip install -e ./open_finance_arg_acme
```

open-finance-arg discovers it via the `open_finance_arg.connectors` entry point — no changes to this
repo. Publish it to PyPI and open a PR that just **adds it to the gallery** below
so others find it.

### Path B — bundle it in this repo (a PR)

Best for widely-used providers you want maintained here:

1. Scaffold with `open-finance-arg new-connector`, then move the package into `connectors/<name>/`
   and wire it into `connectors/__init__.py` (follow an existing connector).
2. Add `build`/`parse` unit tests under `tests/` against a **redacted** fixture.
3. Add your connector to the **gallery** in `README.md` — credit yourself.
4. Open a PR. CI runs `ruff` + `pytest` on Python 3.11–3.13.

### Connector PR checklist

- [ ] Registers only when configured (gated on its credential env var)
- [ ] Read-only; write-guard stays happy
- [ ] `build`/`parse` are pure and unit-tested against redacted fixtures
- [ ] Documented its env vars in `.env.example`
- [ ] Added to the README connector gallery (with your handle)

## Recognition

Every merged connector gets **credited in the README gallery** with your GitHub
handle, and you're the natural person we'll `@` for questions about that provider.
Good first contributions are labeled [`good-first-issue`](https://github.com/pedromarotta/open-finance-arg/labels/good-first-issue);
provider requests live under [`connector`](https://github.com/pedromarotta/open-finance-arg/labels/connector).

## Other changes

Bug fixes, API/SDK improvements, and docs are all welcome — open an issue first
for anything large so we can agree on the shape. Keep PRs focused; match the
surrounding style (`ruff` enforces the basics); add tests for new logic.

## Commit / PR hygiene

- Small, focused commits with clear messages.
- Green CI (`ruff check .` and `pytest -q`) before requesting review.
- Reference issues you close (`Closes #123`).
