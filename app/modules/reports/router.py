"""HTTP endpoints for Commission I Reporting, Analytics, Export & Audit History."""

from datetime import date
from typing import Optional

from fastapi import APIRouter, Path, Query, status
from fastapi.responses import FileResponse

from app.core.response import ApiErrorResponse
from app.models.dependencies import DatabaseSession
from app.modules.advocacy.models import FormatEkspor, ModePrivasiEkspor, StatusEkspor
from app.modules.reports.dependencies import CsrfProtection, ReportExportAuth
from app.modules.reports.schemas import (
    ActivityTypeFilter,
    ReportExportRecordResponse,
    ReportExportRequest,
    ReportHistoryListResponse,
    ReportPeriodPreset,
    ReportPreviewResponse,
    ReportType,
    SlaStatusFilter,
)
from app.modules.reports.service import ReportsService

router = APIRouter(prefix="/dashboard/reports", tags=["Reports — Analytics & Export"])

_REPORT_ERROR_RESPONSES = {
    status.HTTP_400_BAD_REQUEST: {"model": ApiErrorResponse},
    status.HTTP_401_UNAUTHORIZED: {"model": ApiErrorResponse},
    status.HTTP_403_FORBIDDEN: {"model": ApiErrorResponse},
    status.HTTP_404_NOT_FOUND: {"model": ApiErrorResponse},
    status.HTTP_410_GONE: {"model": ApiErrorResponse},
    status.HTTP_422_UNPROCESSABLE_CONTENT: {"model": ApiErrorResponse},
    status.HTTP_429_TOO_MANY_REQUESTS: {"model": ApiErrorResponse},
    status.HTTP_500_INTERNAL_SERVER_ERROR: {"model": ApiErrorResponse},
    status.HTTP_503_SERVICE_UNAVAILABLE: {"model": ApiErrorResponse},
}


@router.get(
    "/history",
    response_model=ReportHistoryListResponse,
    status_code=status.HTTP_200_OK,
    summary="Daftar riwayat audit ekspor laporan terpaginasi (report.export)",
    responses=_REPORT_ERROR_RESPONSES,
)
async def list_report_export_history(
    actor_ctx: ReportExportAuth,
    db: DatabaseSession,
    q: Optional[str] = Query(None, max_length=150, description="Pencarian nomor dokumen, nama file, atau filter"),
    type: Optional[ReportType] = Query(None, alias="type"),
    period: Optional[str] = Query(None, max_length=30),
    export_format: Optional[FormatEkspor] = Query(None, alias="format"),
    export_status: Optional[StatusEkspor] = Query(None, alias="status"),
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
) -> ReportHistoryListResponse:
    """List paginated immutable audit rows from `riwayat_ekspor`."""
    return await ReportsService.list_export_history(
        db,
        actor_ctx=actor_ctx,
        search=q,
        jenis_laporan=type,
        preset_periode=period,
        export_format=export_format,
        status_ekspor=export_status,
        page=page,
        limit=limit,
    )


@router.get(
    "/export",
    response_model=ReportPreviewResponse,
    status_code=status.HTTP_200_OK,
    summary="Alias read-only pratinjau laporan terpadu sesuai kontrak awal (report.export)",
    responses=_REPORT_ERROR_RESPONSES,
)
async def preview_report_legacy_alias(
    _actor_ctx: ReportExportAuth,
    db: DatabaseSession,
    report_type: ReportType = Query(ReportType.REKAP_ASPIRASI, alias="type"),
    privacy_mode: ModePrivasiEkspor = Query(ModePrivasiEkspor.STANDAR_KELEMBAGAAN, alias="privacy"),
    preset_periode: ReportPeriodPreset = Query(ReportPeriodPreset.ALL, alias="periodPreset"),
    period: str = Query("all", max_length=16),
    date_from: Optional[date] = Query(None, alias="startDate"),
    date_to: Optional[date] = Query(None, alias="endDate"),
    kategori_id: Optional[int] = Query(None, ge=1),
    urgensi: Optional[str] = Query(None, max_length=30),
    unit_tujuan: Optional[str] = Query(None, max_length=150),
    status_filter: Optional[str] = Query(None, alias="status", max_length=50),
    status_verifikasi: Optional[str] = Query(None, max_length=40),
    fakultas_id: Optional[int] = Query(None, ge=1),
    lokasi_id: Optional[int] = Query(None, ge=1),
    penanggung_jawab_id: Optional[int] = Query(None, ge=1),
    sla_status: Optional[SlaStatusFilter] = Query(None),
    activity_type: Optional[ActivityTypeFilter] = Query(None),
    recommendation_status: Optional[str] = Query(None, max_length=50),
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
) -> ReportPreviewResponse:
    """Read-only compatibility preview endpoint delegating to unified AnalyticsCore."""
    ctx = await ReportsService.resolve_context_async(
        db,
        report_type=report_type,
        privacy_mode=privacy_mode,
        preset_periode=preset_periode,
        period=period,
        date_from=date_from,
        date_to=date_to,
        kategori_id=kategori_id,
        urgensi=urgensi,
        unit_tujuan=unit_tujuan,
        status=status_filter,
        status_verifikasi=status_verifikasi,
        fakultas_id=fakultas_id,
        lokasi_id=lokasi_id,
        penanggung_jawab_id=penanggung_jawab_id,
        sla_status=sla_status,
        activity_type=activity_type,
        recommendation_status=recommendation_status,
    )
    return await ReportsService.get_preview(db, ctx=ctx, page=page, limit=limit)


@router.get(
    "/{report_type}/preview",
    response_model=ReportPreviewResponse,
    status_code=status.HTTP_200_OK,
    summary="Pratinjau terpadu KPI, grafik, perbandingan periode, dan tabel laporan (report.export)",
    responses=_REPORT_ERROR_RESPONSES,
)
async def preview_report_analytics_and_data(
    _actor_ctx: ReportExportAuth,
    db: DatabaseSession,
    report_type: ReportType,
    privacy_mode: ModePrivasiEkspor = Query(ModePrivasiEkspor.STANDAR_KELEMBAGAAN),
    preset_periode: ReportPeriodPreset = Query(ReportPeriodPreset.ALL),
    period: str = Query("all", max_length=16),
    date_from: Optional[date] = Query(None),
    date_to: Optional[date] = Query(None),
    kategori_id: Optional[int] = Query(None, ge=1),
    urgensi: Optional[str] = Query(None, max_length=30),
    unit_tujuan: Optional[str] = Query(None, max_length=150),
    status_filter: Optional[str] = Query(None, alias="status", max_length=50),
    status_verifikasi: Optional[str] = Query(None, max_length=40),
    fakultas_id: Optional[int] = Query(None, ge=1),
    lokasi_id: Optional[int] = Query(None, ge=1),
    penanggung_jawab_id: Optional[int] = Query(None, ge=1),
    sla_status: Optional[SlaStatusFilter] = Query(None),
    activity_type: Optional[ActivityTypeFilter] = Query(None),
    recommendation_status: Optional[str] = Query(None, max_length=50),
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
) -> ReportPreviewResponse:
    """Return consistent KPI, chart series, comparison, and paginated rows for any report type."""
    ctx = await ReportsService.resolve_context_async(
        db,
        report_type=report_type,
        privacy_mode=privacy_mode,
        preset_periode=preset_periode,
        period=period,
        date_from=date_from,
        date_to=date_to,
        kategori_id=kategori_id,
        urgensi=urgensi,
        unit_tujuan=unit_tujuan,
        status=status_filter,
        status_verifikasi=status_verifikasi,
        fakultas_id=fakultas_id,
        lokasi_id=lokasi_id,
        penanggung_jawab_id=penanggung_jawab_id,
        sla_status=sla_status,
        activity_type=activity_type,
        recommendation_status=recommendation_status,
    )
    return await ReportsService.get_preview(db, ctx=ctx, page=page, limit=limit)


@router.post(
    "/{report_type}/export",
    response_model=ReportExportRecordResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Ekspor laporan resmi PDF/XLSX/CSV ke penyimpanan privat + catat riwayat_ekspor (report.export)",
    responses=_REPORT_ERROR_RESPONSES,
)
async def export_report_document(
    actor_ctx: ReportExportAuth,
    _csrf: CsrfProtection,
    report_type: ReportType,
    payload: ReportExportRequest,
    db: DatabaseSession,
) -> ReportExportRecordResponse:
    """Compile analytics/rows identically to preview, render file asynchronously, and record audit."""
    return await ReportsService.generate_export(
        db,
        actor_ctx=actor_ctx,
        report_type=report_type,
        payload=payload,
    )


@router.get(
    "/{export_id}/download",
    status_code=status.HTTP_200_OK,
    summary="Unduh berkas laporan privat hasil ekspor yang masih berlaku (report.export)",
    responses=_REPORT_ERROR_RESPONSES,
)
async def download_exported_report(
    actor_ctx: ReportExportAuth,
    db: DatabaseSession,
    export_id: int = Path(..., ge=1),
) -> FileResponse:
    """Stream private report artifact after RBAC, audit-internal ownership, path, and TTL checks."""
    resolved = await ReportsService.resolve_export_download(
        db,
        actor_ctx=actor_ctx,
        export_id=export_id,
    )
    return FileResponse(
        path=resolved.file_path,
        media_type=resolved.media_type,
        filename=resolved.filename,
        content_disposition_type="attachment",
    )
