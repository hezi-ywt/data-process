'''Lazy re-exports for adapter packages (PEP 562).

Each adapter package's ``__init__`` eagerly exposes only its ``base``
interfaces and driver-free helpers. Concrete adapters, together with the
third-party drivers they import, load on first attribute access. That keeps
``import data_process`` and the pipeline free of optional dependencies while
``from data_process.catalog import PostgresCatalog`` keeps working.
'''

from __future__ import annotations

from importlib import import_module
from typing import Any, Callable, Mapping


def lazy_exports(
    package: str,
    exports: Mapping[str, str],
) -> Callable[[str], Any]:
    '''Build a module ``__getattr__`` that resolves ``name`` on first access.

    ``exports`` maps an attribute name to a module path relative to
    ``package``, for example ``{'PostgresCatalog': '.postgres'}``.
    '''

    def __getattr__(name: str) -> Any:
        try:
            module_name = exports[name]
        except KeyError:
            raise AttributeError(
                f'module {package!r} has no attribute {name!r}'
            ) from None
        return getattr(import_module(module_name, package), name)

    return __getattr__
