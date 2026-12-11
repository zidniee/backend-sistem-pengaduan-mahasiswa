"""Advocacy operations (audiences, strategic issue bank, parliament agendas, and export audit models)."""

from importlib import import_module
from typing import Any

_EXPORTS: dict[str, tuple[str, str]] = {
    "AdvocacyService": ("app.modules.advocacy.service", "AdvocacyService"),
    "advocacy_router": ("app.modules.advocacy.router", "router"),
    "router": ("app.modules.advocacy.router", "router"),
}

__all__ = list(_EXPORTS.keys())


def __getattr__(name: str) -> Any:
    if name not in _EXPORTS:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_path, attr_name = _EXPORTS[name]
    module = import_module(module_path)
    return getattr(module, attr_name)
