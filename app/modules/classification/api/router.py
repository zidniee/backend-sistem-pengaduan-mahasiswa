"""FastAPI router for Human-in-the-Loop ML classification review, validation, and re-classification."""

from typing import Annotated

from fastapi import APIRouter, Depends, Path, status

from app.core.response import ApiErrorResponse
from app.models.dependencies import DatabaseSession
from app.modules.auth.cookies import require_csrf
from app.modules.classification.api.schemas import (
    ClassificationOverviewResponse,
    ReclassifyAspirationResponse,
    ValidateClassificationRequest,
    ValidateClassificationResponse,
)
from app.modules.classification.services.classification_service import ClassificationService
from app.modules.rbac import AuthorizationContext, PermissionCode, require_permissions

router = APIRouter(
    prefix="/dashboard/aspirations",
    tags=["Classification — ML & HITL"],
)

ClassificationValidateAuth = Annotated[
    AuthorizationContext,
    Depends(require_permissions(PermissionCode.CLASSIFICATION_VALIDATE)),
]
CsrfProtection = Annotated[None, Depends(require_csrf)]

_CLASSIFICATION_ERROR_RESPONSES = {
    status.HTTP_400_BAD_REQUEST: {"model": ApiErrorResponse},
    status.HTTP_401_UNAUTHORIZED: {"model": ApiErrorResponse},
    status.HTTP_403_FORBIDDEN: {"model": ApiErrorResponse},
    status.HTTP_404_NOT_FOUND: {"model": ApiErrorResponse},
    status.HTTP_409_CONFLICT: {"model": ApiErrorResponse},
    status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ApiErrorResponse},
    status.HTTP_429_TOO_MANY_REQUESTS: {"model": ApiErrorResponse},
    status.HTTP_500_INTERNAL_SERVER_ERROR: {"model": ApiErrorResponse},
    status.HTTP_503_SERVICE_UNAVAILABLE: {"model": ApiErrorResponse},
}


@router.get(
    "/{aspiration_id}/classification",
    response_model=ClassificationOverviewResponse,
    status_code=status.HTTP_200_OK,
    summary="Ringkasan prediksi ML dan riwayat validasi HITL aspirasi (classification.validate)",
    responses=_CLASSIFICATION_ERROR_RESPONSES,
)
async def get_aspiration_classification(
    _actor_ctx: ClassificationValidateAuth,
    db: DatabaseSession,
    aspiration_id: int = Path(..., ge=1),
) -> ClassificationOverviewResponse:
    """Inspect ML recommendations, append-only prediction history, and HITL validation logs."""
    return await ClassificationService.get_aspiration_classification(
        db,
        aspiration_id=aspiration_id,
    )


@router.post(
    "/{aspiration_id}/classification/validate",
    response_model=ValidateClassificationResponse,
    status_code=status.HTTP_200_OK,
    summary="Validasi, koreksi, atau penetapan manual klasifikasi HITL (classification.validate)",
    responses=_CLASSIFICATION_ERROR_RESPONSES,
)
async def validate_aspiration_classification(
    actor_ctx: ClassificationValidateAuth,
    _csrf: CsrfProtection,
    payload: ValidateClassificationRequest,
    db: DatabaseSession,
    aspiration_id: int = Path(..., ge=1),
) -> ValidateClassificationResponse:
    """Approve ML prediction, correct targets, or manually classify while preserving ML audit trail."""
    return await ClassificationService.validate_classification(
        db,
        actor_ctx=actor_ctx,
        aspiration_id=aspiration_id,
        payload=payload,
    )


@router.post(
    "/{aspiration_id}/reclassify",
    response_model=ReclassifyAspirationResponse,
    status_code=status.HTTP_200_OK,
    summary="Jalankan re-klasifikasi ML dengan artifact aktif tanpa menimpa riwayat (classification.validate)",
    responses=_CLASSIFICATION_ERROR_RESPONSES,
)
async def reclassify_aspiration(
    actor_ctx: ClassificationValidateAuth,
    _csrf: CsrfProtection,
    db: DatabaseSession,
    aspiration_id: int = Path(..., ge=1),
) -> ReclassifyAspirationResponse:
    """Re-run Linear SVM + TF-IDF inference, append to `prediksi_ml`, and preserve human decisions."""
    return await ClassificationService.reclassify_aspiration(
        db,
        actor_ctx=actor_ctx,
        aspiration_id=aspiration_id,
    )
