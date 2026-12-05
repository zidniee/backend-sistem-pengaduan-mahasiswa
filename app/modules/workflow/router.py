from typing import Annotated, Optional

from fastapi import APIRouter, Depends, Path, Query, status

from app.core.response import ApiErrorResponse
from app.models.dependencies import DatabaseSession
from app.modules.auth.cookies import require_csrf
from app.modules.rbac import (
    AuthorizationContext,
    PermissionCode,
    require_any_permission,
    require_permissions,
)
from app.modules.workflow.schemas import (
    AspirationVerifyUpdateRequest,
    AssignCasePicRequest,
    AssignCasePicResponse,
    CaseHistoryResponse,
    DashboardAspirationDetailResponse,
    DashboardAspirationListResponse,
    DashboardAspirationMutationResponse,
    PromoteAspirationRequest,
    UpdateCaseRequest,
)
from app.modules.workflow.service import WorkflowService

intake_router = APIRouter(prefix="/dashboard/aspirations", tags=["Workflow — Intake Aspirasi"])
cases_router = APIRouter(prefix="/dashboard/cases", tags=["Workflow — Kasus Operasional"])
router = APIRouter()

AspirationViewAuth = Annotated[
    AuthorizationContext,
    Depends(require_permissions(PermissionCode.ASPIRATION_VIEW)),
]
AspirationVerifyAuth = Annotated[
    AuthorizationContext,
    Depends(require_permissions(PermissionCode.ASPIRATION_VERIFY)),
]
AspirationAssignAuth = Annotated[
    AuthorizationContext,
    Depends(require_permissions(PermissionCode.ASPIRATION_ASSIGN)),
]
CaseReadAuth = Annotated[
    AuthorizationContext,
    Depends(require_any_permission(PermissionCode.ASPIRATION_VIEW, PermissionCode.CASE_VIEW_OWN)),
]
CaseUpdateAuth = Annotated[
    AuthorizationContext,
    Depends(require_any_permission(PermissionCode.ASPIRATION_UPDATE, PermissionCode.ASPIRATION_RESOLVE)),
]
CsrfProtection = Annotated[None, Depends(require_csrf)]

_WORKFLOW_ERROR_RESPONSES = {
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


# ===========================================================================
# 1. Commission I Intake Queue & Verification (/api/v1/dashboard/aspirations)
# ===========================================================================


@intake_router.get(
    "",
    response_model=DashboardAspirationListResponse,
    status_code=status.HTTP_200_OK,
    summary="Daftar antrean intake aspirasi Komisi I terpaginasi (aspiration.view)",
    responses=_WORKFLOW_ERROR_RESPONSES,
)
async def list_dashboard_aspirations(
    _actor_ctx: AspirationViewAuth,
    db: DatabaseSession,
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1, le=100),
    search: Optional[str] = Query(None, max_length=150),
    status_verifikasi: Optional[str] = Query(None, max_length=40),
    status_filter: Optional[str] = Query(None, alias="status", max_length=40),
    urgensi: Optional[str] = Query(None, max_length=30),
    kategori_id: Optional[int] = Query(None, ge=1),
    is_publik: Optional[bool] = Query(None),
    sort_by: str = Query("created_at", max_length=30),
    sort_order: str = Query("desc", max_length=10),
) -> DashboardAspirationListResponse:
    """List intake aspirations with privacy-safe projection and search oracle prevention."""
    return await WorkflowService.list_intake_aspirations(
        db,
        page=page,
        limit=limit,
        search=search,
        status_verifikasi=status_verifikasi,
        status=status_filter,
        urgensi=urgensi,
        kategori_id=kategori_id,
        is_publik=is_publik,
        sort_by=sort_by,
        sort_order=sort_order,
    )


@intake_router.get(
    "/{aspiration_id}",
    response_model=DashboardAspirationDetailResponse,
    status_code=status.HTTP_200_OK,
    summary="Detail aspirasi intake beserta riwayat status & penugasan (aspiration.view)",
    responses=_WORKFLOW_ERROR_RESPONSES,
)
async def get_dashboard_aspiration_detail(
    actor_ctx: AspirationViewAuth,
    db: DatabaseSession,
    aspiration_id: int = Path(..., ge=1),
) -> DashboardAspirationDetailResponse:
    """Return full aspiration detail with restricted contact projection and audit history."""
    return await WorkflowService.get_intake_aspiration_detail(
        db,
        actor_ctx=actor_ctx,
        aspiration_id=aspiration_id,
    )


@intake_router.patch(
    "/{aspiration_id}",
    response_model=DashboardAspirationMutationResponse,
    status_code=status.HTTP_200_OK,
    summary="Verifikasi intake (accept/request_info/reopen_verification/reject) & kurasi publikasi",
    responses=_WORKFLOW_ERROR_RESPONSES,
)
async def verify_or_curate_dashboard_aspiration(
    actor_ctx: AspirationVerifyAuth,
    _csrf: CsrfProtection,
    payload: AspirationVerifyUpdateRequest,
    db: DatabaseSession,
    aspiration_id: int = Path(..., ge=1),
) -> DashboardAspirationMutationResponse:
    """Verify an intake aspiration and/or curate `is_publik` with append-only audit trail."""
    return await WorkflowService.verify_or_curate_aspiration(
        db,
        actor_ctx=actor_ctx,
        aspiration_id=aspiration_id,
        payload=payload,
    )


@intake_router.post(
    "/{aspiration_id}/promote",
    response_model=DashboardAspirationMutationResponse,
    status_code=status.HTTP_200_OK,
    summary="Promosikan aspirasi menjadi Kasus Operasional (nomor_kasus, SLA, opsional PIC)",
    responses=_WORKFLOW_ERROR_RESPONSES,
)
async def promote_dashboard_aspiration(
    actor_ctx: AspirationAssignAuth,
    _csrf: CsrfProtection,
    payload: PromoteAspirationRequest,
    db: DatabaseSession,
    aspiration_id: int = Path(..., ge=1),
) -> DashboardAspirationMutationResponse:
    """Promote an eligible aspiration into an operational Commission I case."""
    return await WorkflowService.promote_to_case(
        db,
        actor_ctx=actor_ctx,
        aspiration_id=aspiration_id,
        payload=payload,
    )


# ===========================================================================
# 2. Operational Cases, PIC Assignment & Follow-Up (/api/v1/dashboard/cases)
# ===========================================================================


@cases_router.get(
    "",
    response_model=DashboardAspirationListResponse,
    status_code=status.HTTP_200_OK,
    summary="Daftar kasus operasional terpaginasi (anggota terkunci ke kasus PIC sendiri)",
    responses=_WORKFLOW_ERROR_RESPONSES,
)
async def list_dashboard_cases(
    actor_ctx: CaseReadAuth,
    db: DatabaseSession,
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1, le=100),
    search: Optional[str] = Query(None, max_length=150),
    status_filter: Optional[str] = Query(None, alias="status", max_length=40),
    urgensi: Optional[str] = Query(None, max_length=30),
    kategori_id: Optional[int] = Query(None, ge=1),
    dieskalasi: Optional[bool] = Query(None),
    penanggung_jawab_id: Optional[int] = Query(None, ge=1),
    unassigned: bool = Query(False),
    sort_by: str = Query("created_at", max_length=30),
    sort_order: str = Query("desc", max_length=10),
) -> DashboardAspirationListResponse:
    """List promoted cases; automatically enforces PIC scoping for non-coordinator staff."""
    return await WorkflowService.list_cases(
        db,
        actor_ctx=actor_ctx,
        page=page,
        limit=limit,
        search=search,
        status=status_filter,
        urgensi=urgensi,
        kategori_id=kategori_id,
        dieskalasi=dieskalasi,
        penanggung_jawab_id=penanggung_jawab_id,
        unassigned_only=unassigned,
        sort_by=sort_by,
        sort_order=sort_order,
    )


@cases_router.get(
    "/{case_id}",
    response_model=DashboardAspirationDetailResponse,
    status_code=status.HTTP_200_OK,
    summary="Detail kasus operasional beserta linimasa dan riwayat penugasan (BOLA PIC)",
    responses=_WORKFLOW_ERROR_RESPONSES,
)
async def get_dashboard_case_detail(
    actor_ctx: CaseReadAuth,
    db: DatabaseSession,
    case_id: int = Path(..., ge=1),
) -> DashboardAspirationDetailResponse:
    """Return operational case detail enforcing object-level PIC ownership."""
    return await WorkflowService.get_case_detail(
        db,
        actor_ctx=actor_ctx,
        case_id=case_id,
    )


@cases_router.get(
    "/{case_id}/history",
    response_model=CaseHistoryResponse,
    status_code=status.HTTP_200_OK,
    summary="Riwayat perubahan status, catatan tindak lanjut, dan penugasan PIC kasus (BOLA PIC)",
    responses=_WORKFLOW_ERROR_RESPONSES,
)
async def get_dashboard_case_history(
    actor_ctx: CaseReadAuth,
    db: DatabaseSession,
    case_id: int = Path(..., ge=1),
) -> CaseHistoryResponse:
    """Return ordered append-only status & PIC assignment audit logs for a case."""
    return await WorkflowService.get_case_history(
        db,
        actor_ctx=actor_ctx,
        case_id=case_id,
    )


@cases_router.post(
    "/{case_id}/assign",
    response_model=AssignCasePicResponse,
    status_code=status.HTTP_200_OK,
    summary="Tetapkan atau alihkan PIC kasus operasional (aspiration.assign)",
    responses=_WORKFLOW_ERROR_RESPONSES,
)
async def assign_dashboard_case_pic(
    actor_ctx: AspirationAssignAuth,
    _csrf: CsrfProtection,
    payload: AssignCasePicRequest,
    db: DatabaseSession,
    case_id: int = Path(..., ge=1),
) -> AssignCasePicResponse:
    """Assign or reassign a Commission I staff PIC and record immutable `riwayat_penugasan`."""
    return await WorkflowService.assign_case_pic(
        db,
        actor_ctx=actor_ctx,
        case_id=case_id,
        payload=payload,
    )


@cases_router.patch(
    "/{case_id}",
    response_model=DashboardAspirationMutationResponse,
    status_code=status.HTTP_200_OK,
    summary="Perbarui progres/tindak lanjut kasus, eskalasi, prioritas, penutupan Selesai, atau re-open",
    responses=_WORKFLOW_ERROR_RESPONSES,
)
async def update_dashboard_case(
    actor_ctx: CaseUpdateAuth,
    _csrf: CsrfProtection,
    payload: UpdateCaseRequest,
    db: DatabaseSession,
    case_id: int = Path(..., ge=1),
) -> DashboardAspirationMutationResponse:
    """Update operational case status/notes with state-machine validation, BOLA, and resolve guard."""
    return await WorkflowService.update_case(
        db,
        actor_ctx=actor_ctx,
        case_id=case_id,
        payload=payload,
    )


router.include_router(intake_router)
router.include_router(cases_router)
