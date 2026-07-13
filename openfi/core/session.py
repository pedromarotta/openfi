"""Backend-agnostic session over curl_cffi (default) or httpx.

Operations never import curl_cffi or httpx directly — they take a Session and
call .request(). That keeps operation code identical regardless of backend and
makes it trivial to wrap as MCP tools later (the tool layer owns the Session;
each tool just calls operations).

- curl_cffi: impersonates a real browser's TLS/JA3 + HTTP2 fingerprint, which is
  what typically gets past bank anti-bot. Default.
- httpx: clean, well-behaved client for endpoints that don't fingerprint (most
  REST APIs — Mercado Pago, IBKR Flex, etc.).

The write-guard runs on every request. Block detection raises BlockedError so
the caller knows to consider a browser fallback.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from . import guard
from .config import BaseSettings
from .errors import BlockedError


@dataclass
class Response:
    """Normalized response so callers don't care which backend produced it."""

    status_code: int
    headers: dict[str, str]
    text: str
    url: str
    _json: Any = field(default=None, repr=False)

    def json(self) -> Any:
        if self._json is not None:
            return self._json
        import json as _j

        return _j.loads(self.text)

    @property
    def ok(self) -> bool:
        return 200 <= self.status_code < 300


# Heuristics for "you've been blocked / challenged" rather than a normal error.
_BLOCK_STATUSES = {403, 429}
_BLOCK_MARKERS = (
    "akamai",
    "access denied",
    "request unsuccessful",
    "captcha",
    "/_sec/",
    "incapsula",
    "are you a robot",
)


def _looks_blocked(resp: Response) -> bool:
    if resp.status_code in _BLOCK_STATUSES:
        return True
    body = resp.text[:4000].lower()
    return any(m in body for m in _BLOCK_MARKERS)


class Session:
    """Wraps either a curl_cffi or httpx session behind one request() method."""

    def __init__(self, settings: BaseSettings):
        self.settings = settings
        self._backend = settings.backend
        self._impl = self._build_impl()

    def _build_impl(self):
        proxies = {"http": self.settings.proxy, "https": self.settings.proxy} \
            if self.settings.proxy else None

        if self._backend == "curl_cffi":
            from curl_cffi import requests as cffi  # lazy import

            return cffi.Session(
                impersonate=self.settings.impersonate,
                proxies=proxies,
                timeout=30,
            )
        elif self._backend == "httpx":
            import httpx  # lazy import

            try:
                import h2  # noqa: F401  (HTTP/2 is optional; HTTP/1.1 works fine)
                http2 = True
            except ImportError:
                http2 = False
            return httpx.Client(
                http2=http2,
                follow_redirects=True,
                proxy=self.settings.proxy,
                timeout=30,
            )
        raise ValueError(f"Unknown backend {self._backend!r} (use curl_cffi or httpx)")

    def request(
        self,
        method: str,
        url: str,
        *,
        check_block: bool = True,
        read_post_ok: bool = False,
        extra_mutating: tuple[str, ...] = (),
        **kwargs: Any,
    ) -> Response:
        """Issue a request through the active backend.

        `url` may be absolute or a path (joined onto settings.base_url).
        `read_post_ok` lets a declared read-only operation use POST to fetch data.
        `extra_mutating` adds per-connector mutating-path substrings to the guard.
        Extra kwargs (headers, json, data, params, cookies) pass through to the
        backend; both backends accept the same common names.
        """
        full_url = url if url.startswith("http") else f"{self.settings.base_url}{url}"

        # Read-only enforcement happens here, before anything hits the network.
        guard.check(method, guard.path_of(full_url), self.settings.read_only,
                    read_post_ok=read_post_ok, extra_mutating=extra_mutating)

        raw = self._impl.request(method.upper(), full_url, **kwargs)
        resp = self._normalize(raw)

        if check_block and _looks_blocked(resp):
            raise BlockedError(
                f"{method} {full_url} -> {resp.status_code}: looks like an anti-bot "
                f"block. Consider the browser (Playwright) fallback."
            )
        return resp

    def get(self, url: str, **kw: Any) -> Response:
        return self.request("GET", url, **kw)

    def post(self, url: str, **kw: Any) -> Response:
        return self.request("POST", url, **kw)

    @staticmethod
    def _normalize(raw: Any) -> Response:
        return Response(
            status_code=raw.status_code,
            headers={k: v for k, v in raw.headers.items()},
            text=raw.text,
            url=str(raw.url),
        )

    # cookies are shared on the underlying impl; expose for inspection/persistence
    @property
    def cookies(self):
        return self._impl.cookies

    def seed_cookies(self, cookies: list[dict[str, Any]]) -> int:
        """Seed cookies (Playwright's context.cookies() format) into this session,
        preserving domain/path so they're sent to the right host.

        Returns how many were seeded. Used by Playwright login fallbacks.
        """
        n = 0
        for c in cookies:
            name, value = c.get("name"), c.get("value")
            if not name:
                continue
            domain = c.get("domain", "") or ""
            path = c.get("path", "/") or "/"
            secure = bool(c.get("secure", False))
            if self._backend == "curl_cffi":
                self._impl.cookies.set(name, value, domain=domain, path=path, secure=secure)
            else:  # httpx
                self._impl.cookies.set(name, value, domain=domain.lstrip("."), path=path)
            n += 1
        return n

    def close(self) -> None:
        close = getattr(self._impl, "close", None)
        if close:
            close()

    def __enter__(self) -> "Session":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def make_session(settings: BaseSettings) -> Session:
    return Session(settings)
