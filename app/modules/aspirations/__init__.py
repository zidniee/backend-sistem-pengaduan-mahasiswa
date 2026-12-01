from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from app.modules.aspirations.models import (
        Aspirasi,
        Kategori,
        Lampiran,
        ModeIdentitas,
        StatusAspirasi,
        StatusVerifikasi,
        SurveiKepuasan,
        TipeLampiran,
        UrgensiAspirasi,
    )
    from app.modules.aspirations.repository import CategoryRepository
    from app.modules.aspirations.router import meta_router, router as aspirations_router
    from app.modules.aspirations.schemas import CategoryListResponse, CategoryResponse
    from app.modules.aspirations.service import CategoryService

_EXPORTS: dict[str, tuple[str, str]] = {
    "ModeIdentitas": ("app.modules.aspirations.models", "ModeIdentitas"),
    "StatusVerifikasi": ("app.modules.aspirations.models", "StatusVerifikasi"),
    "StatusAspirasi": ("app.modules.aspirations.models", "StatusAspirasi"),
    "UrgensiAspirasi": ("app.modules.aspirations.models", "UrgensiAspirasi"),
    "TipeLampiran": ("app.modules.aspirations.models", "TipeLampiran"),
    "Kategori": ("app.modules.aspirations.models", "Kategori"),
    "Aspirasi": ("app.modules.aspirations.models", "Aspirasi"),
    "Lampiran": ("app.modules.aspirations.models", "Lampiran"),
    "SurveiKepuasan": ("app.modules.aspirations.models", "SurveiKepuasan"),
    "CategoryRepository": ("app.modules.aspirations.repository", "CategoryRepository"),
    "CategoryService": ("app.modules.aspirations.service", "CategoryService"),
    "CategoryResponse": ("app.modules.aspirations.schemas", "CategoryResponse"),
    "CategoryListResponse": ("app.modules.aspirations.schemas", "CategoryListResponse"),
    "meta_router": ("app.modules.aspirations.router", "meta_router"),
    "aspirations_router": ("app.modules.aspirations.router", "router"),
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
