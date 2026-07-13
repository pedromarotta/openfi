"""HTTP REST surface for openfi (FastAPI). See `openfi.api.app.create_app`."""

from .app import create_app

__all__ = ["create_app"]
