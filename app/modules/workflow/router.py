from datetime import date
from typing import Optional

from fastapi import APIRouter, Path, Query, status
from fastapi.responses import FileResponse

from app.core.response import ApiErrorResponse
from app.models.dependencies import DatabaseSession
from app.modules.workflow.dependencies import (
    AspirationAssignAuth,
    AspirationCreateAndVerifyAuth,
    AspirationVerifyAuth,
    AspirationViewAuth,
    CaseReadAuth,
    CaseUpdateAuth,
    CsrfProtection,
)
from app.modules.workflow.schemas import (
    AspirationVerifyUpdateRequest,
    AssignCasePicRequest,
    AssignCasePicResponse,
    CaseHistoryResponse,
    DashboardAspirationDetailResponse,
    DashboardAspirationListResponse,
    DashboardAspirationMutationResponse,
    DashboardManualAspirationCreateRequest,
    PromoteAspirationRequest,
    UpdateCaseRequest,
)
from app.modules.workflow.service import WorkflowService

intake_router = APIRouter(prefix="/dashboard/aspirations", tags=["Workflow — Intake Aspirasi"])
cases_router = APIRouter(prefix="/dashboard/cases", tags=["Workflow — Kasus Operasional"])
attachments_router = APIRouter(prefix="/dashboard/attachments", tags=["Workflow — Lampiran Kasus"])
router = APIRouter()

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
    unit_tujuan: Optional[str] = Query(None, max_length=150),
    date_from: Optional[date] = Query(None),
    date_to: Optional[date] = Query(None),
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
        unit_tujuan=unit_tujuan,
        date_from=date_from,
        date_to=date_to,
        is_publik=is_publik,
        sort_by=sort_by,
        sort_order=sort_order,
    )


@intake_router.post(
    "",
    response_model=DashboardAspirationMutationResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Catat aspirasi manual langsung oleh Koordinator Komisi I dari dashboard",
    responses=_WORKFLOW_ERROR_RESPONSES,
)
async def create_dashboard_aspiration(
    actor_ctx: AspirationCreateAndVerifyAuth,
    _csrf: CsrfProtection,
    payload: DashboardManualAspirationCreateRequest,
    db: DatabaseSession,
) -> DashboardAspirationMutationResponse:
    """Create a manual dashboard intake aspiration with post-commit ML inference."""
    return await WorkflowService.create_manual_aspiration(
        db,
        actor_ctx=actor_ctx,
        payload=payload,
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
    unit_tujuan: Optional[str] = Query(None, max_length=150),
    dieskalasi: Optional[bool] = Query(None),
    penanggung_jawab_id: Optional[int] = Query(None, ge=1),
    unassigned: bool = Query(False),
    sla_from: Optional[date] = Query(None),
    sla_to: Optional[date] = Query(None),
    overdue: Optional[bool] = Query(None),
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
        unit_tujuan=unit_tujuan,
        dieskalasi=dieskalasi,
        penanggung_jawab_id=penanggung_jawab_id,
        unassigned_only=unassigned,
        sla_from=sla_from,
        sla_to=sla_to,
        overdue=overdue,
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


@attachments_router.get(
    "/{attachment_id}/download",
    status_code=status.HTTP_200_OK,
    summary="Unduh berkas lampiran privat kasus secara terautentikasi (BOLA PIC)",
    responses=_WORKFLOW_ERROR_RESPONSES,
)
async def download_dashboard_attachment(
    actor_ctx: CaseReadAuth,
    db: DatabaseSession,
    attachment_id: int = Path(..., ge=1),
) -> FileResponse:
    """Stream private attachment outside webroot after RBAC & object-level PIC ownership checks."""
    resolved = await WorkflowService.resolve_attachment_download(
        db,
        actor_ctx=actor_ctx,
        attachment_id=attachment_id,
    )
    return FileResponse(
        path=resolved.file_path,
        media_type=resolved.media_type,
        filename=resolved.filename,
        content_disposition_type="attachment",
    )


router.include_router(intake_router)
router.include_router(cases_router)
router.include_router(attachments_router)
