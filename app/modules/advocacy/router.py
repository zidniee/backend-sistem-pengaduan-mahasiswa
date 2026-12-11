"""FastAPI router for Commission I Advocacy Management (Audiensi, Bank Isu & Agenda Parlemen)."""

from datetime import date
from typing import Optional

from fastapi import APIRouter, Path, Query, status

from app.core.response import ApiErrorResponse
from app.models.dependencies import DatabaseSession
from app.modules.advocacy.dependencies import AdvocacyManageAuth, CsrfProtection
from app.modules.advocacy.schemas import (
    AgendaCreateRequest,
    AgendaItem,
    AgendaListResponse,
    AgendaMutationResponse,
    AgendaUpdateRequest,
    AudienceCreateRequest,
    AudienceItem,
    AudienceListResponse,
    AudienceMutationResponse,
    AudienceUpdateRequest,
    IssueCreateRequest,
    IssueItem,
    IssueListResponse,
    IssueMappingResponse,
    IssueMutationResponse,
    IssueUpdateRequest,
)
from app.modules.advocacy.service import AdvocacyService

audiences_router = APIRouter(prefix="/dashboard/audiences", tags=["Advocacy — Audiensi"])
issues_router = APIRouter(prefix="/dashboard/issues", tags=["Advocacy — Bank Isu"])
agendas_router = APIRouter(prefix="/dashboard/agendas", tags=["Advocacy — Agenda Parlemen"])
router = APIRouter()

_ADVOCACY_ERROR_RESPONSES = {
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


@audiences_router.get(
    "",
    response_model=AudienceListResponse,
    status_code=status.HTTP_200_OK,
    summary="Daftar log audiensi kampus terpaginasi (advocacy.manage)",
    responses=_ADVOCACY_ERROR_RESPONSES,
)
async def list_audiences(
    _actor_ctx: AdvocacyManageAuth,
    db: DatabaseSession,
    search: Optional[str] = Query(None, max_length=150),
    status_filter: Optional[str] = Query(None, alias="status", max_length=40),
    unit_tujuan: Optional[str] = Query(None, max_length=150),
    date_from: Optional[date] = Query(None),
    date_to: Optional[date] = Query(None),
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1, le=100),
) -> AudienceListResponse:
    """List non-deleted Commission I audience records with filters and pagination."""
    return await AdvocacyService.list_audiences(
        db,
        search=search,
        status=status_filter,
        unit_tujuan=unit_tujuan,
        date_from=date_from,
        date_to=date_to,
        page=page,
        limit=limit,
    )


@audiences_router.get(
    "/{audience_id}",
    response_model=AudienceItem,
    status_code=status.HTTP_200_OK,
    summary="Detail log audiensi kampus beserta tautan aspirasi bebas PII (advocacy.manage)",
    responses=_ADVOCACY_ERROR_RESPONSES,
)
async def get_audience_detail(
    _actor_ctx: AdvocacyManageAuth,
    db: DatabaseSession,
    audience_id: int = Path(..., ge=1),
) -> AudienceItem:
    """Fetch a single non-deleted audience record with linked aspiration summaries."""
    return await AdvocacyService.get_audience_detail(db, audience_id=audience_id)


@audiences_router.post(
    "",
    response_model=AudienceMutationResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Catat log audiensi kampus baru dengan relasi aspirasi (advocacy.manage)",
    responses=_ADVOCACY_ERROR_RESPONSES,
)
async def create_audience(
    actor_ctx: AdvocacyManageAuth,
    _csrf: CsrfProtection,
    payload: AudienceCreateRequest,
    db: DatabaseSession,
) -> AudienceMutationResponse:
    """Create a campus audience record and link validated non-deleted aspirations."""
    return await AdvocacyService.create_audience(
        db,
        actor_ctx=actor_ctx,
        payload=payload,
    )


@audiences_router.patch(
    "/{audience_id}",
    response_model=AudienceMutationResponse,
    status_code=status.HTTP_200_OK,
    summary="Perbarui log audiensi, hasil, atau relasi aspirasi terkait (advocacy.manage)",
    responses=_ADVOCACY_ERROR_RESPONSES,
)
async def update_audience(
    actor_ctx: AdvocacyManageAuth,
    _csrf: CsrfProtection,
    payload: AudienceUpdateRequest,
    db: DatabaseSession,
    audience_id: int = Path(..., ge=1),
) -> AudienceMutationResponse:
    """Update an audience record and optionally synchronize `audiensi_aspirasi` links."""
    return await AdvocacyService.update_audience(
        db,
        actor_ctx=actor_ctx,
        audience_id=audience_id,
        payload=payload,
    )


@audiences_router.delete(
    "/{audience_id}",
    response_model=AudienceMutationResponse,
    status_code=status.HTTP_200_OK,
    summary="Arsipkan (soft delete) log audiensi kampus (advocacy.manage)",
    responses=_ADVOCACY_ERROR_RESPONSES,
)
async def delete_audience(
    actor_ctx: AdvocacyManageAuth,
    _csrf: CsrfProtection,
    db: DatabaseSession,
    audience_id: int = Path(..., ge=1),
) -> AudienceMutationResponse:
    """Soft-delete an audience log while preserving audit integrity."""
    return await AdvocacyService.delete_audience(
        db,
        actor_ctx=actor_ctx,
        audience_id=audience_id,
    )


# ===========================================================================
# Stage 3: Bank Isu / Rekomendasi Isu & Pemetaan Isu (/dashboard/issues)
# ===========================================================================


@issues_router.get(
    "",
    response_model=IssueListResponse,
    status_code=status.HTTP_200_OK,
    summary="Daftar rekomendasi Bank Isu terpaginasi + ringkasan pemetaan isu (advocacy.manage)",
    responses=_ADVOCACY_ERROR_RESPONSES,
)
async def list_issues(
    _actor_ctx: AdvocacyManageAuth,
    db: DatabaseSession,
    search: Optional[str] = Query(None, max_length=150),
    kategori_id: Optional[int] = Query(None, ge=1),
    urgensi: Optional[str] = Query(None, max_length=30),
    unit_tujuan: Optional[str] = Query(None, max_length=150),
    cakupan_kampus: Optional[str] = Query(None, max_length=150),
    status_filter: Optional[str] = Query(None, alias="status", max_length=40),
    include_mapping: bool = Query(True),
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1, le=100),
) -> IssueListResponse:
    """List non-deleted issue recommendations with optional issue mapping KPIs."""
    return await AdvocacyService.list_issues(
        db,
        search=search,
        kategori_id=kategori_id,
        urgensi=urgensi,
        unit_tujuan=unit_tujuan,
        cakupan_kampus=cakupan_kampus,
        status=status_filter,
        include_mapping=include_mapping,
        page=page,
        limit=limit,
    )


@issues_router.get(
    "/mapping",
    response_model=IssueMappingResponse,
    status_code=status.HTTP_200_OK,
    summary="Analisis agregat Pemetaan Isu bebas PII & klaster rekomendasi (advocacy.manage)",
    responses=_ADVOCACY_ERROR_RESPONSES,
)
async def get_issue_mapping(
    _actor_ctx: AdvocacyManageAuth,
    db: DatabaseSession,
    preset_periode: Optional[str] = Query(None, max_length=30),
    period: str = Query("all", max_length=16),
    date_from: Optional[date] = Query(None),
    date_to: Optional[date] = Query(None),
    kategori_id: Optional[int] = Query(None, ge=1),
    urgensi: Optional[str] = Query(None, max_length=30),
    unit_tujuan: Optional[str] = Query(None, max_length=150),
    fakultas_id: Optional[int] = Query(None, ge=1),
    lokasi_id: Optional[int] = Query(None, ge=1),
    recommendation_status: Optional[str] = Query(None, max_length=40),
) -> IssueMappingResponse:
    """Return PII-free issue clusters and analytics distributions reusing ReportsRepository."""
    return await AdvocacyService.get_issue_mapping(
        db,
        preset_periode=preset_periode,
        period=period,
        date_from=date_from,
        date_to=date_to,
        kategori_id=kategori_id,
        urgensi=urgensi,
        unit_tujuan=unit_tujuan,
        fakultas_id=fakultas_id,
        lokasi_id=lokasi_id,
        recommendation_status=recommendation_status,
    )


@issues_router.get(
    "/{issue_id}",
    response_model=IssueItem,
    status_code=status.HTTP_200_OK,
    summary="Detail rekomendasi isu strategis (advocacy.manage)",
    responses=_ADVOCACY_ERROR_RESPONSES,
)
async def get_issue_detail(
    _actor_ctx: AdvocacyManageAuth,
    db: DatabaseSession,
    issue_id: int = Path(..., ge=1),
) -> IssueItem:
    """Fetch a single non-deleted strategic issue recommendation."""
    return await AdvocacyService.get_issue_detail(db, issue_id=issue_id)


@issues_router.post(
    "",
    response_model=IssueMutationResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Tambahkan rekomendasi kebijakan baru ke Bank Isu (advocacy.manage)",
    responses=_ADVOCACY_ERROR_RESPONSES,
)
async def create_issue(
    actor_ctx: AdvocacyManageAuth,
    _csrf: CsrfProtection,
    payload: IssueCreateRequest,
    db: DatabaseSession,
) -> IssueMutationResponse:
    """Create a strategic issue recommendation with unique code and canonical unit/category."""
    return await AdvocacyService.create_issue(
        db,
        actor_ctx=actor_ctx,
        payload=payload,
    )


@issues_router.patch(
    "/{issue_id}",
    response_model=IssueMutationResponse,
    status_code=status.HTTP_200_OK,
    summary="Perbarui rekomendasi isu strategis atau status kajian/rektorat (advocacy.manage)",
    responses=_ADVOCACY_ERROR_RESPONSES,
)
async def update_issue(
    actor_ctx: AdvocacyManageAuth,
    _csrf: CsrfProtection,
    payload: IssueUpdateRequest,
    db: DatabaseSession,
    issue_id: int = Path(..., ge=1),
) -> IssueMutationResponse:
    """Partially update an existing strategic issue recommendation."""
    return await AdvocacyService.update_issue(
        db,
        actor_ctx=actor_ctx,
        issue_id=issue_id,
        payload=payload,
    )


@issues_router.delete(
    "/{issue_id}",
    response_model=IssueMutationResponse,
    status_code=status.HTTP_200_OK,
    summary="Arsipkan (soft delete) rekomendasi isu strategis (advocacy.manage)",
    responses=_ADVOCACY_ERROR_RESPONSES,
)
async def delete_issue(
    actor_ctx: AdvocacyManageAuth,
    _csrf: CsrfProtection,
    db: DatabaseSession,
    issue_id: int = Path(..., ge=1),
) -> IssueMutationResponse:
    """Soft-delete a strategic issue recommendation."""
    return await AdvocacyService.delete_issue(
        db,
        actor_ctx=actor_ctx,
        issue_id=issue_id,
    )


# ===========================================================================
# Stage 4: Agenda Parlemen (/dashboard/agendas)
# ===========================================================================


@agendas_router.get(
    "",
    response_model=AgendaListResponse,
    status_code=status.HTTP_200_OK,
    summary="Daftar jadwal agenda parlemen terpaginasi dengan filter periode UTC (advocacy.manage)",
    responses=_ADVOCACY_ERROR_RESPONSES,
)
async def list_agendas(
    _actor_ctx: AdvocacyManageAuth,
    db: DatabaseSession,
    search: Optional[str] = Query(None, max_length=150),
    jenis: Optional[str] = Query(None, max_length=80),
    status_filter: Optional[str] = Query(None, alias="status", max_length=40),
    period: str = Query("all", max_length=16),
    date_from: Optional[date] = Query(None),
    date_to: Optional[date] = Query(None),
    page: int = Query(1, ge=1),
    limit: int = Query(10, ge=1, le=100),
) -> AgendaListResponse:
    """List non-deleted parliament agendas with UTC period/date filters and pagination."""
    return await AdvocacyService.list_agendas(
        db,
        search=search,
        jenis=jenis,
        status=status_filter,
        period=period,
        date_from=date_from,
        date_to=date_to,
        page=page,
        limit=limit,
    )


@agendas_router.get(
    "/{agenda_id}",
    response_model=AgendaItem,
    status_code=status.HTTP_200_OK,
    summary="Detail jadwal agenda parlemen (advocacy.manage)",
    responses=_ADVOCACY_ERROR_RESPONSES,
)
async def get_agenda_detail(
    _actor_ctx: AdvocacyManageAuth,
    db: DatabaseSession,
    agenda_id: int = Path(..., ge=1),
) -> AgendaItem:
    """Fetch a single non-deleted parliament agenda record."""
    return await AdvocacyService.get_agenda_detail(db, agenda_id=agenda_id)


@agendas_router.post(
    "",
    response_model=AgendaMutationResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Jadwalkan agenda parlemen baru (advocacy.manage)",
    responses=_ADVOCACY_ERROR_RESPONSES,
)
async def create_agenda(
    actor_ctx: AdvocacyManageAuth,
    _csrf: CsrfProtection,
    payload: AgendaCreateRequest,
    db: DatabaseSession,
) -> AgendaMutationResponse:
    """Schedule a new parliament agenda with validated time range formatting."""
    return await AdvocacyService.create_agenda(
        db,
        actor_ctx=actor_ctx,
        payload=payload,
    )


@agendas_router.patch(
    "/{agenda_id}",
    response_model=AgendaMutationResponse,
    status_code=status.HTTP_200_OK,
    summary="Perbarui jadwal atau status agenda parlemen (advocacy.manage)",
    responses=_ADVOCACY_ERROR_RESPONSES,
)
async def update_agenda(
    actor_ctx: AdvocacyManageAuth,
    _csrf: CsrfProtection,
    payload: AgendaUpdateRequest,
    db: DatabaseSession,
    agenda_id: int = Path(..., ge=1),
) -> AgendaMutationResponse:
    """Partially update an existing parliament agenda."""
    return await AdvocacyService.update_agenda(
        db,
        actor_ctx=actor_ctx,
        agenda_id=agenda_id,
        payload=payload,
    )


@agendas_router.delete(
    "/{agenda_id}",
    response_model=AgendaMutationResponse,
    status_code=status.HTTP_200_OK,
    summary="Arsipkan (soft delete) agenda parlemen (advocacy.manage)",
    responses=_ADVOCACY_ERROR_RESPONSES,
)
async def delete_agenda(
    actor_ctx: AdvocacyManageAuth,
    _csrf: CsrfProtection,
    db: DatabaseSession,
    agenda_id: int = Path(..., ge=1),
) -> AgendaMutationResponse:
    """Soft-delete a parliament agenda record."""
    return await AdvocacyService.delete_agenda(
        db,
        actor_ctx=actor_ctx,
        agenda_id=agenda_id,
    )


router.include_router(audiences_router)
router.include_router(issues_router)
router.include_router(agendas_router)
