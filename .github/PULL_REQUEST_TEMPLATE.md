<!-- Thanks for contributing to open-finance-arg! Keep this light — delete what doesn't apply. -->

## What & why

<!-- What does this change and why? Link any issue: "Closes #123". -->

## Type

- [ ] New connector
- [ ] Bug fix
- [ ] Feature / improvement
- [ ] Docs

## Checklist

- [ ] `ruff check .` passes
- [ ] `pytest -q` passes
- [ ] New/changed logic has tests (parse/build are pure — test them against a **redacted** fixture)
- [ ] No secrets, tokens, real balances, or account numbers in code, fixtures, or logs

## For a new connector

- [ ] Registers only when configured (gated on its credential env var)
- [ ] Read-only — no state-mutating requests (the write-guard must stay happy)
- [ ] Fixtures are redacted/synthetic (see `tools/redact_response.py`)
- [ ] Added a row to the connector gallery in `README.md` (credit yourself!)

<!-- By submitting, you agree your contribution is licensed under the project's MIT license. -->
