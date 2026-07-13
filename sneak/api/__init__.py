"""HTTP REST surface for sneak (FastAPI). See `sneak.api.app.create_app`."""

from .app import create_app

__all__ = ["create_app"]
