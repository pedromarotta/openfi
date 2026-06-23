"""Turn a real response body into a redacted fixture.

The HAR you exported had no response bodies, so the committed fixtures are
synthetic guesses. Once you run a real read-only call (e.g. via
scripts/explore.py) save its JSON to a file and run this to scrub account-
identifying values before saving it under tests/fixtures/.

Usage:
  # from a saved raw JSON response:
  python tools/redact_response.py raw.json -o tests/fixtures/get_seccion_mis_cuentas.json

  # or pull a specific entry's response straight out of a HAR that DID capture bodies:
  python tools/redact_response.py captures/new.har --har-index 100 -o tests/fixtures/foo.json

Redaction masks the *values* of keys that look identifying (numbers, CBU, alias,
balances, amounts, descriptions, names, document numbers) while preserving the
JSON shape and types — so parser tests stay meaningful but no real data lands in
git. Tune SENSITIVE_KEYS for your case.
"""

from __future__ import annotations

import argparse
import json
import re
import sys

SENSITIVE_KEYS = (
    "numero", "cbu", "cvu", "alias", "saldo", "importe", "monto",
    "descripcion", "concepto", "comprobante", "nombre", "titular",
    "documento", "dni", "cuit", "cuil", "tarjeta", "iban", "email", "mail",
)


def _is_sensitive(key: str) -> bool:
    k = key.lower()
    return any(s in k for s in SENSITIVE_KEYS)


def _mask(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return 0
    if isinstance(value, str):
        # keep es-AR number-ish strings looking like numbers, else REDACTED
        if re.fullmatch(r"[-\d.,\s$]+", value.strip()):
            return "0,00"
        return "REDACTED"
    return value


def redact(obj):
    if isinstance(obj, dict):
        return {
            k: (_mask(v) if _is_sensitive(k) and not isinstance(v, (dict, list))
                else redact(v))
            for k, v in obj.items()
        }
    if isinstance(obj, list):
        return [redact(x) for x in obj]
    return obj


def _load(args) -> object:
    if args.har_index is not None:
        har = json.load(open(args.source, encoding="utf-8"))
        entry = har["log"]["entries"][args.har_index]
        text = entry["response"]["content"].get("text", "")
        if not text:
            sys.exit(f"HAR entry {args.har_index} has no response body captured.")
        return json.loads(text)
    return json.load(open(args.source, encoding="utf-8"))


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("source", help="raw JSON file, or a HAR (with --har-index)")
    ap.add_argument("--har-index", type=int, help="redact this HAR entry's response body")
    ap.add_argument("-o", "--out", help="write redacted fixture here (default: stdout)")
    args = ap.parse_args(argv)

    redacted = redact(_load(args))
    redacted = {"_note": "REDACTED from a real response via tools/redact_response.py",
                **(redacted if isinstance(redacted, dict) else {"data": redacted})}
    out = json.dumps(redacted, indent=2, ensure_ascii=False)

    if args.out:
        open(args.out, "w", encoding="utf-8").write(out + "\n")
        print(f"wrote {args.out}")
    else:
        print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
