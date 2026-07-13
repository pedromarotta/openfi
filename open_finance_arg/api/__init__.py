"""HTTP REST surface for open-finance-arg (FastAPI). See `open_finance_arg.api.app.create_app`."""

from .app import create_app

__all__ = ["create_app"]
