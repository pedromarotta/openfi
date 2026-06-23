"""Base settings shared by every connector. No network, no remote storage.

Each connector subclasses `BaseSettings` with its own env-prefixed fields and a
`load_settings()` that reads them via python-dotenv. The transport knobs
(backend/impersonate/base_url/read_only/proxy) live here so the shared `Session`
can consume any connector's settings by duck typing.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

# Repo root = parent of the core/ package (i.e. the project directory).
REPO_ROOT = Path(__file__).resolve().parent.parent


def _bool(value: str | None, default: bool) -> bool:
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class BaseSettings:
    """Cross-cutting transport settings. Connectors extend this."""

    backend: str = "curl_cffi"     # "curl_cffi" | "httpx"
    impersonate: str = "chrome"    # curl_cffi target, e.g. "chrome"
    base_url: str = ""             # default host requests are joined onto
    read_only: bool = True
    proxy: str | None = None

    def require(self, *fields: str) -> None:
        """Raise if any named setting is empty — call this in operations that need it."""
        missing = [f for f in fields if not getattr(self, f, "")]
        if missing:
            raise ValueError(
                f"Missing required settings {missing}. Fill them into .env "
                f"(see .env.example)."
            )
