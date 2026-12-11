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
    from app.modules.aspirations.privacy import (
        AspirationPrivacyPolicy,
        InternalListReporterProjection,
        RestrictedFollowUpContact,
    )
    from app.modules.aspirations.repository import (
        AspirationRepository,
        CategoryRepository,
        MasterLookupRepository,
    )
    from app.modules.aspirations.router import (
        meta_router,
        my_router,
        public_router,
        router as aspirations_router,
    )
    from app.modules.aspirations.schemas import (
        CategoryListResponse,
        CategoryResponse,
        MyAspirationDetailResponse,
        MyAspirationListResponse,
        MyAspirationSummaryResponse,
        PublicAspirationCreateRequest,
        PublicAspirationCreateResponse,
        PublicFeedItemResponse,
        PublicFeedListResponse,
        PublicLocationStatItem,
        PublicMonthlyTrendItem,
        PublicStatisticsResponse,
        PublicStatisticsSummary,
        PublicStatusStatItem,
        PublicSurveyCreateRequest,
        PublicSurveyResponse,
        PublicTimelineItemResponse,
        PublicTrackItemResponse,
        PublicTrackRequest,
        PublicTrackResponse,
    )
    from app.modules.aspirations.service import AspirationService, CategoryService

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
    "AspirationPrivacyPolicy": ("app.modules.aspirations.privacy", "AspirationPrivacyPolicy"),
    "RestrictedFollowUpContact": ("app.modules.aspirations.privacy", "RestrictedFollowUpContact"),
    "InternalListReporterProjection": (
        "app.modules.aspirations.privacy",
        "InternalListReporterProjection",
    ),
    "CategoryRepository": ("app.modules.aspirations.repository", "CategoryRepository"),
    "MasterLookupRepository": ("app.modules.aspirations.repository", "MasterLookupRepository"),
    "AspirationRepository": ("app.modules.aspirations.repository", "AspirationRepository"),
    "CategoryService": ("app.modules.aspirations.service", "CategoryService"),
    "AspirationService": ("app.modules.aspirations.service", "AspirationService"),
    "CategoryResponse": ("app.modules.aspirations.schemas", "CategoryResponse"),
    "CategoryListResponse": ("app.modules.aspirations.schemas", "CategoryListResponse"),
    "PublicAspirationCreateRequest": (
        "app.modules.aspirations.schemas",
        "PublicAspirationCreateRequest",
    ),
    "PublicAspirationCreateResponse": (
        "app.modules.aspirations.schemas",
        "PublicAspirationCreateResponse",
    ),
    "PublicTrackRequest": ("app.modules.aspirations.schemas", "PublicTrackRequest"),
    "PublicTimelineItemResponse": ("app.modules.aspirations.schemas", "PublicTimelineItemResponse"),
    "PublicTrackItemResponse": ("app.modules.aspirations.schemas", "PublicTrackItemResponse"),
    "PublicTrackResponse": ("app.modules.aspirations.schemas", "PublicTrackResponse"),
    "PublicFeedItemResponse": ("app.modules.aspirations.schemas", "PublicFeedItemResponse"),
    "PublicFeedListResponse": ("app.modules.aspirations.schemas", "PublicFeedListResponse"),
    "PublicSurveyCreateRequest": ("app.modules.aspirations.schemas", "PublicSurveyCreateRequest"),
    "PublicSurveyResponse": ("app.modules.aspirations.schemas", "PublicSurveyResponse"),
    "PublicStatisticsSummary": ("app.modules.aspirations.schemas", "PublicStatisticsSummary"),
    "PublicCategoryStatItem": ("app.modules.aspirations.schemas", "PublicCategoryStatItem"),
    "PublicStatusStatItem": ("app.modules.aspirations.schemas", "PublicStatusStatItem"),
    "PublicLocationStatItem": ("app.modules.aspirations.schemas", "PublicLocationStatItem"),
    "PublicMonthlyTrendItem": ("app.modules.aspirations.schemas", "PublicMonthlyTrendItem"),
    "PublicStatisticsResponse": ("app.modules.aspirations.schemas", "PublicStatisticsResponse"),
    "MyAspirationSummaryResponse": ("app.modules.aspirations.schemas", "MyAspirationSummaryResponse"),
    "MyAspirationListResponse": ("app.modules.aspirations.schemas", "MyAspirationListResponse"),
    "MyAspirationDetailResponse": ("app.modules.aspirations.schemas", "MyAspirationDetailResponse"),
    "meta_router": ("app.modules.aspirations.router", "meta_router"),
    "public_router": ("app.modules.aspirations.router", "public_router"),
    "my_router": ("app.modules.aspirations.router", "my_router"),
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
