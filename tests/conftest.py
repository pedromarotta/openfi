"""Make the repo root importable so `core` / `connectors` resolve under pytest."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import dotenv

# Connectors call load_dotenv() when imported, which would find the developer's real
# .env in the repo. In tests only an explicit path is read.
_load_dotenv = dotenv.load_dotenv
dotenv.load_dotenv = lambda path=None, **kw: _load_dotenv(path, **kw) if path else False
