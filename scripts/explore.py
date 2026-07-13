"""Drive the read-only replay locally.

Login goes through the Playwright fallback (real browser does Galicia's
client-side encryption + MFA); the resulting cookies are seeded into a fast
curl_cffi Session and reused from disk until they expire. Read-only operations
then run over the HTTP path.

    python scripts/explore.py list
    python scripts/explore.py login                 # browser login, save cookies
    python scripts/explore.py run get_seccion_mis_cuentas
    python scripts/explore.py run get_movimientos_cuenta            # default 90d range
    python scripts/explore.py run get_movimientos_cuenta --param fd=01/05/2026 --param fh=04/06/2026
    python scripts/explore.py run get_seccion_mis_cuentas --fresh   # force browser re-login

Nothing is persisted remotely. Cookies live in galicia.storage.json (gitignored).
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from pathlib import Path

# Allow running as a plain script without installing the package.
sys.path.insert(0, __file__.rsplit("/scripts/", 1)[0])

from open_finance_arg.connectors.galicia.config import load_settings        # noqa: E402
from open_finance_arg.core.errors import BlockedError                        # noqa: E402
from open_finance_arg.connectors.galicia import operations as ops           # noqa: E402


def _jsonable(obj):
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return dataclasses.asdict(obj)
    if isinstance(obj, list):
        return [_jsonable(x) for x in obj]
    return obj


def _parse_params(pairs: list[str]) -> dict[str, str]:
    out = {}
    for p in pairs or []:
        if "=" not in p:
            raise SystemExit(f"--param expects key=value, got {p!r}")
        k, v = p.split("=", 1)
        out[k] = v
    return out


def _get_session(settings, *, fresh: bool):
    """Reuse saved cookies, else drive the browser login (Playwright fallback)."""
    from open_finance_arg.connectors.galicia.fallback import playwright_login as pw

    if not fresh:
        session = pw.session_from_saved_cookies(settings)
        if session is not None:
            return session
    return pw.session_from_browser_login(settings, headless=False, persist=True)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("list", help="list registered operations")
    sub.add_parser("login", help="browser login via Playwright, save cookies")

    p_run = sub.add_parser("run", help="run an operation")
    p_run.add_argument("operation")
    p_run.add_argument("--param", action="append", default=[], help="key=value (repeatable)")
    p_run.add_argument("--fresh", action="store_true", help="force browser re-login")
    p_run.add_argument("--raw", metavar="FILE",
                       help="save the untouched response body to FILE (feed to "
                            "tools/redact_response.py). Saved even if parsing fails.")

    args = ap.parse_args(argv)
    settings = load_settings()

    if args.cmd == "list":
        for name, op in ops.REGISTRY.items():
            print(f"{name:<26} [{op.transport:<7}] {op.description}")
        return 0

    if args.cmd == "login":
        from open_finance_arg.connectors.galicia.fallback import playwright_login as pw
        cookies = pw.login_and_get_cookies(settings, headless=False)
        pw.save_cookies(cookies)
        print(f"Logged in. Saved {len(cookies)} cookies to {pw.COOKIE_FILE}")
        return 0

    if args.cmd == "run":
        op = ops.REGISTRY.get(args.operation)
        if not op:
            raise SystemExit(f"unknown operation {args.operation!r}; try `list`")
        params = _parse_params(args.param)

        # Browser-driven ops (movements): the SSO token can't be replayed over
        # curl, so drive Playwright instead.
        if op.transport == "browser":
            from open_finance_arg.connectors.galicia.fallback import playwright_movimientos as pm
            fd, fh = params.get("fd"), params.get("fh")
            # convenience: --param days=30 -> fd/fh = last 30 days
            if not (fd and fh) and params.get("days"):
                import datetime as _dt
                today = _dt.date.today()
                fh = today.strftime("%d/%m/%Y")
                fd = (today - _dt.timedelta(days=int(params["days"]))).strftime("%d/%m/%Y")
            raw = pm.fetch_movimientos_raw(
                settings,
                account_index=int(params.get("account_index", 0)),
                fd=fd, fh=fh,
                motivo=params.get("motivo", "Todos"),
                pagina=int(params.get("pagina", 0)),
                headless=False, reuse_session=not args.fresh, capture_to=args.raw,
            )
            from open_finance_arg.core.session import Response as _R
            print(json.dumps(_jsonable(op.parse(_R(200, {}, raw, "browser://"))),
                             indent=2, ensure_ascii=False))
            return 0

        # Fast curl replay over the cookie-seeded session.
        try:
            session = _get_session(settings, fresh=args.fresh)
            with session:
                # Fetch the raw response first so we can dump it before parsing.
                resp = ops.fetch_raw(session, op, params)
                if args.raw:
                    Path(args.raw).write_text(resp.text, encoding="utf-8")
                    print(f"raw response saved: HTTP {resp.status_code}, "
                          f"{len(resp.text)} bytes -> {args.raw}", file=sys.stderr)
                try:
                    result = op.parse(resp)
                    print(json.dumps(_jsonable(result), indent=2, ensure_ascii=False))
                except Exception as e:
                    if args.raw:
                        print(f"parse did not match ({type(e).__name__}: {e}). "
                              f"Raw body is saved — regenerate the fixture with "
                              f"tools/redact_response.py and fix _parse_* field names.",
                              file=sys.stderr)
                        return 0
                    raise
        except BlockedError as e:
            print(f"\nBLOCKED: {e}\n-> cookies may be stale; retry with --fresh.",
                  file=sys.stderr)
            return 2
        return 0

    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
