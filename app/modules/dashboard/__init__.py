"""Commission I Dashboard Summary & Team module with PEP 562 lazy exports."""

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from fastapi import APIRouter

    from app.modules.dashboard.service import DashboardService

_EXPORTS: dict[str, tuple[str, str]] = {
    "DashboardService": ("app.modules.dashboard.service", "DashboardService"),
    "dashboard_router": ("app.modules.dashboard.router", "router"),
}

__all__ = list(_EXPORTS.keys())


def __getattr__(name: str) -> Any:
    target = _EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_path, attr_name = target
    value = getattr(import_module(module_path), attr_name)
    globals()[name] = value
    return value
