"""Reporting & Analytics module (KPI, charts, paginated tables, and secure exports)."""

from importlib import import_module
from typing import Any

_EXPORTS: dict[str, tuple[str, str]] = {
    "AnalyticsCore": ("app.modules.reports.analytics", "AnalyticsCore"),
    "ReportsService": ("app.modules.reports.service", "ReportsService"),
    "reports_router": ("app.modules.reports.router", "router"),
    "router": ("app.modules.reports.router", "router"),
}

__all__ = list(_EXPORTS.keys())


def __getattr__(name: str) -> Any:
    if name not in _EXPORTS:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_path, attr_name = _EXPORTS[name]
    module = import_module(module_path)
    return getattr(module, attr_name)
