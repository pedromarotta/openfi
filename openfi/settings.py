"""Service-level settings (the *server* config, distinct from a connector's).

Read from the environment (a local `.env` is loaded if python-dotenv is present),
so the same knobs work for `openfi serve`, Docker, or a systemd unit.

    OPENFI_DB_PATH      path to the SQLite store          (default: ./finance.db)
    OPENFI_API_KEYS     comma-separated API keys apps use to authenticate
                       (unset => OPEN mode: no auth, this machine only)
    OPENFI_API_HOST     bind host                          (default: 127.0.0.1)
    OPENFI_API_PORT     bind port                          (default: 8000)
    OPENFI_CORS_ORIGINS comma-separated allowed origins    (default: none)
"""

from __future__ import annotations

import os
from dataclasses import dataclass


def _csv(name: str) -> list[str]:
    return [x.strip() for x in os.getenv(name, "").split(",") if x.strip()]


# Without API keys the service only listens on, and answers to, these.
LOCAL_HOSTS = ("127.0.0.1", "localhost", "::1")


@dataclass(frozen=True)
class ServiceSettings:
    db_path: str | None = None
    api_keys: tuple[str, ...] = ()
    host: str = "127.0.0.1"
    port: int = 8000
    cors_origins: tuple[str, ...] = ()

    @property
    def auth_enabled(self) -> bool:
        return bool(self.api_keys)


def load_service_settings() -> ServiceSettings:
    # Load .env if available; never required.
    try:
        from dotenv import load_dotenv

        load_dotenv()
    except Exception:
        pass

    return ServiceSettings(
        db_path=os.getenv("OPENFI_DB_PATH") or None,
        api_keys=tuple(_csv("OPENFI_API_KEYS")),
        host=os.getenv("OPENFI_API_HOST", "127.0.0.1"),
        port=int(os.getenv("OPENFI_API_PORT", "8000")),
        cors_origins=tuple(_csv("OPENFI_CORS_ORIGINS")),
    )
