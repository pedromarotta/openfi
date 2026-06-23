"""Turn a captured browser request into an Operation stub.

Workflow:
  1. In the browser Network tab, right-click the request you care about.
  2. Either "Save all as HAR" (whole session) or "Copy > Copy as cURL".
  3. Feed it to this script; it prints a RequestSpec you can paste into
     galicia/operations.py and the headers worth keeping.

Usage:
  python tools/har_to_request.py capture.har               # list entries
  python tools/har_to_request.py capture.har --index 12    # dump one entry as a RequestSpec
  python tools/har_to_request.py capture.har --grep accounts

This is local-only and read-only: it parses files you saved, makes no network
calls, and writes nothing back.
"""

from __future__ import annotations

import argparse
import json
import sys
from urllib.parse import urlsplit

# Headers that are connection/automatic noise — drop them from the stub.
_DROP_HEADERS = {
    "host", "content-length", "connection", "accept-encoding",
    ":method", ":path", ":authority", ":scheme",
}


def load_entries(har_path: str) -> list[dict]:
    with open(har_path, "r", encoding="utf-8") as fh:
        har = json.load(fh)
    return har.get("log", {}).get("entries", [])


def _headers(entry_req: dict) -> dict[str, str]:
    out = {}
    for h in entry_req.get("headers", []):
        name = h.get("name", "")
        if name.lower() in _DROP_HEADERS:
            continue
        out[name] = h.get("value", "")
    return out


def _body(entry_req: dict):
    post = entry_req.get("postData")
    if not post:
        return None, None
    text = post.get("text")
    if not text:
        return None, None
    mime = (post.get("mimeType") or "").lower()
    if "json" in mime:
        try:
            return json.loads(text), None  # (json, data)
        except json.JSONDecodeError:
            pass
    return None, text


def to_spec(entry: dict) -> str:
    req = entry["request"]
    url = req["url"]
    split = urlsplit(url)
    path = split.path + (("?" + split.query) if split.query else "")
    method = req["method"]
    headers = _headers(req)
    js, data = _body(req)

    lines = [
        "RequestSpec(",
        f"    method={method!r},",
        f"    path={path!r},  # host was {split.scheme}://{split.netloc}",
    ]
    if headers:
        lines.append(f"    headers={json.dumps(headers, indent=8, ensure_ascii=False)},")
    if js is not None:
        lines.append(f"    json={json.dumps(js, indent=8, ensure_ascii=False)},")
    if data is not None:
        lines.append(f"    data={data!r},")
    lines.append(")")
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("har", help="path to a .har file exported from the Network tab")
    ap.add_argument("--index", type=int, help="dump entry N as a RequestSpec")
    ap.add_argument("--grep", help="only list entries whose URL contains this substring")
    args = ap.parse_args(argv)

    entries = load_entries(args.har)

    if args.index is not None:
        if not 0 <= args.index < len(entries):
            print(f"index out of range (0..{len(entries) - 1})", file=sys.stderr)
            return 1
        print(to_spec(entries[args.index]))
        return 0

    for i, e in enumerate(entries):
        req = e["request"]
        url = req["url"]
        if args.grep and args.grep.lower() not in url.lower():
            continue
        status = e.get("response", {}).get("status", "?")
        print(f"[{i:>3}] {req['method']:<6} {status} {url}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
