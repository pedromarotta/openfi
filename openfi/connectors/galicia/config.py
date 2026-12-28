"""Settings loaded from the local .env. No network, no remote storage."""

from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv

from openfi.core.config import _bool  # shared; single source of truth


@dataclass(frozen=True)
class Settings:
    dni: str          # -> DocumentNumber (plaintext)
    usuario: str      # -> UserName
    clave: str        # -> EncriptedPassword (encrypted client-side, see operations.login)

    backend: str          # "curl_cffi" | "httpx"
    impersonate: str      # curl_cffi target, e.g. "chrome"
    base_url: str         # onlinebanking host (dashboard calls)
    cuentas_url: str      # cuentas host (movements calls, reached via SSO)
    read_only: bool
    proxy: str | None

    def require(self, *fields: str) -> None:
        """Raise if any named setting is empty — call this in operations that need it."""
        missing = [f for f in fields if not getattr(self, f, "")]
        if missing:
            raise ValueError(
                f"Missing required settings {missing}. Fill them into .env "
                f"(see .env.example)."
            )


def load_settings(env_file: str | os.PathLike[str] | None = None) -> Settings:
    """Load .env into a Settings object (searches from the current directory when
    no explicit env_file is given).

    Does not override variables already present in the real environment, so you
    can also export them transiently for a one-off run.
    """
    load_dotenv(env_file or None, override=False)

    return Settings(
        dni=os.getenv("GALICIA_DNI", ""),
        usuario=os.getenv("GALICIA_USUARIO", ""),
        clave=os.getenv("GALICIA_CLAVE", ""),
        backend=os.getenv("GALICIA_BACKEND", "curl_cffi").strip() or "curl_cffi",
        impersonate=os.getenv("GALICIA_IMPERSONATE", "chrome").strip() or "chrome",
        base_url=(os.getenv("GALICIA_BASE_URL", "").strip()
                  or "https://onlinebanking.bancogalicia.com.ar").rstrip("/"),
        cuentas_url=os.getenv(
            "GALICIA_CUENTAS_URL", "https://cuentas.bancogalicia.com.ar"
        ).rstrip("/"),
        read_only=_bool(os.getenv("GALICIA_READ_ONLY"), default=True),
        proxy=(os.getenv("GALICIA_PROXY") or "").strip() or None,
    )
