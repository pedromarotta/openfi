"""The build_request / parse_response Operation machinery, shared by connectors.

    operation := Operation(name, description, build, parse, read_only, transport)
    build(params, settings) -> RequestSpec      # pure: no I/O
    parse(response)         -> typed model       # pure: no I/O

`run(session, op, params)` is the single funnel (build -> request -> parse) a
future MCP server / the sync orchestrator calls for curl/api-transport ops.
Because build/parse are pure, they're trivially unit-testable against a saved
response fixture. Browser-transport ops are driven by a connector's fallback
module instead, reusing the same `parse`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from .config import BaseSettings
from .errors import AuthError, ConnectorError
from .session import Response, Session


@dataclass
class RequestSpec:
    """A backend-agnostic description of one HTTP call. No I/O — just data."""

    method: str
    path: str                                   # path joined onto base_url, or absolute URL
    headers: dict[str, str] = field(default_factory=dict)
    params: dict[str, Any] = field(default_factory=dict)
    json: Any | None = None
    data: Any | None = None

    def to_kwargs(self) -> dict[str, Any]:
        kw: dict[str, Any] = {}
        if self.headers:
            kw["headers"] = self.headers
        if self.params:
            kw["params"] = self.params
        if self.json is not None:
            kw["json"] = self.json
        if self.data is not None:
            kw["data"] = self.data
        return kw


@dataclass
class Operation:
    name: str
    description: str
    build: Callable[[dict[str, Any], BaseSettings], RequestSpec]
    parse: Callable[[Response], Any]
    read_only: bool = True
    # "curl"/"api": fast replay over the Session (run() below).
    # "browser": driven through Playwright (a connector's fallback module),
    # because of a stateful/non-replayable step (e.g. SSO). parse() is reused.
    transport: str = "curl"
    # Optional multi-step driver for ops that aren't a single request (e.g. an
    # MP report: POST create -> poll -> GET download). Signature
    # (session, settings, params) -> raw text; the orchestrator then calls
    # parse() on a synthetic Response wrapping that text. When set, it takes
    # precedence over build()/run().
    driver: Callable[..., str] | None = None
    # The POST from build() only fetches data; the guard refuses it otherwise. A driver
    # passes read_post_ok=True on its own requests instead.
    read_post: bool = False


def fetch_raw(
    session: Session, op: Operation, params: dict[str, Any] | None = None
) -> Response:
    """Build + request, returning the raw Response WITHOUT parsing.

    Use this to capture a real response body for fixtures/debugging when the
    inferred parser field names might not match yet.
    """
    spec = op.build(params or {}, session.settings)
    return session.request(
        spec.method, spec.path, read_post_ok=op.read_post, **spec.to_kwargs()
    )


def run(session: Session, op: Operation, params: dict[str, Any] | None = None) -> Any:
    """Execute an operation end-to-end: build -> request -> parse.

    An HTTP error raises before parse: a parser that tolerates missing keys would
    read an error body as "no accounts" and the sync would count as ok."""
    resp = fetch_raw(session, op, params)
    if resp.status_code >= 400:
        error = AuthError if resp.status_code == 401 else ConnectorError
        raise error(f"{op.name} -> HTTP {resp.status_code}")
    return op.parse(resp)


# ---------------------------------------------------------------------------
# Generic parse helpers reused across connectors.
# ---------------------------------------------------------------------------
def _first_list(d: dict[str, Any], *keys: str) -> list[Any]:
    """Return the first present key whose value is a list (shape-tolerant)."""
    for k in keys:
        v = d.get(k)
        if isinstance(v, list):
            return v
    return []


def _num(v: Any) -> float | None:
    """Coerce an amount (number, or es-AR '1.234,56' / '$ 1.234,56' string)."""
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace("$", "").replace(" ", "")
    # es-AR formatting: '.' thousands, ',' decimal
    s = s.replace(".", "").replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def _ccy_from_label(*labels: str) -> str:
    """Derive currency from amount-label markers (U$D vs $)."""
    for lab in labels:
        if "U$D" in lab or "USD" in lab:   # check before "$" — U$D contains $
            return "USD"
        if "$" in lab:
            return "ARS"
    return ""


def _safe_json(resp: Response) -> dict[str, Any] | None:
    try:
        data = resp.json()
        return data if isinstance(data, dict) else {"_": data}
    except Exception:
        return None
