"""Make the repo root importable so `core` / `connectors` resolve under pytest."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
