"""Commission I workflow domain package with PEP 562 lazy exports."""

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from fastapi import APIRouter

    from app.modules.workflow.models import RiwayatPenugasan, RiwayatStatus

_EXPORTS: dict[str, tuple[str, str]] = {
    "RiwayatStatus": ("app.modules.workflow.models", "RiwayatStatus"),
    "RiwayatPenugasan": ("app.modules.workflow.models", "RiwayatPenugasan"),
    "workflow_router": ("app.modules.workflow.router", "router"),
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
