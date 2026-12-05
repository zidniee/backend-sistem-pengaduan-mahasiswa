"""Master data domain package with PEP 562 lazy exports (fakultas, program_studi, lokasi_kejadian)."""

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from fastapi import APIRouter

    from app.modules.master.models import Fakultas, LokasiKejadian, ProgramStudi

_EXPORTS: dict[str, tuple[str, str]] = {
    "Fakultas": ("app.modules.master.models", "Fakultas"),
    "ProgramStudi": ("app.modules.master.models", "ProgramStudi"),
    "LokasiKejadian": ("app.modules.master.models", "LokasiKejadian"),
    "master_router": ("app.modules.master.router", "router"),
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
