"""Connector discovery — bundled connectors + third-party plugins.

`load_connectors()` populates `core.registry.CONNECTORS` from two sources:

1. **Bundled** connectors in this repo (`connectors` package), imported for their
   registration side effects (unchanged from the CLI's original behaviour).
2. **Installed plugins** advertised under the `open_finance_arg.connectors` entry-point group.
   Any pip-installed package can ship a connector by declaring, in its packaging
   metadata::

       [project.entry-points."open_finance_arg.connectors"]
       my_bank = "my_bank_connector"          # module imported for its register() side effect
       # or point at a callable that registers on call:
       my_bank = "my_bank_connector:setup"

   The target is either a module (imported so its top-level `register(...)` runs)
   or a `module:callable` that we import and call with no args.

Discovery is idempotent and resilient: a plugin that raises on import is logged
and skipped rather than taking down the whole service. Call `load_connectors()`
once at process start (the API and CLI both do).
"""

from __future__ import annotations

import importlib
import logging
from importlib import metadata

log = logging.getLogger("open_finance_arg.bootstrap")

ENTRY_POINT_GROUP = "open_finance_arg.connectors"

_loaded = False


def load_connectors(*, reload: bool = False) -> list[str]:
    """Import bundled connectors and every installed `open_finance_arg.connectors` plugin.

    Returns the list of registered connector names. Safe to call more than once;
    pass `reload=True` to force re-discovery (e.g. in tests).
    """
    global _loaded
    from open_finance_arg.core.registry import CONNECTORS

    if _loaded and not reload:
        return sorted(CONNECTORS)

    _load_bundled()
    _load_entry_points()

    _loaded = True
    return sorted(CONNECTORS)


def _load_bundled() -> None:
    try:
        from open_finance_arg import connectors  # noqa: F401  registers bundled specs on import
    except Exception as e:  # a broken bundled connector shouldn't kill the service
        log.warning("failed importing bundled connectors: %s", e)


def _load_entry_points() -> None:
    for ep in _iter_entry_points(ENTRY_POINT_GROUP):
        try:
            target = ep.load()  # module, or callable if "module:attr"
            if callable(target):
                target()
            log.info("loaded connector plugin %r from %s", ep.name, ep.value)
        except Exception as e:
            log.warning("failed loading connector plugin %r (%s): %s",
                        ep.name, ep.value, e)


def _iter_entry_points(group: str):
    """importlib.metadata.entry_points across Python versions (>=3.10 selectable)."""
    eps = metadata.entry_points()
    select = getattr(eps, "select", None)
    if select is not None:
        return list(eps.select(group=group))
    return list(eps.get(group, []))  # pragma: no cover  (pre-3.10 fallback)


def import_module_safe(dotted: str):
    """Import a dotted module path, returning None on failure (for the scaffolder)."""
    try:
        return importlib.import_module(dotted)
    except Exception as e:
        log.warning("could not import %s: %s", dotted, e)
        return None
