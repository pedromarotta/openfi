"""Backward-compatible shim: `python cli.py ...` now delegates to the `open-finance-arg` CLI.

Prefer the installed `open-finance-arg` console script (see pyproject `[project.scripts]`).
This file keeps the original `python cli.py list|sync|status` invocation working
and adds `serve` / `new-connector`.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from open_finance_arg.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
