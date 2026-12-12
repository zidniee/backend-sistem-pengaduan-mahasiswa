"""Business orchestration for Reporting & Analytics preview, export, history, and download."""

import asyncio
import calendar
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
import math
from pathlib import Path
import secrets
from typing import Dict, FrozenSet, Optional, Tuple

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import (
    AppException,
    BadRequestException,
    ForbiddenException,
    NotFoundException,
)
from app.core.logging import get_logger
from app.core.response import build_pagination_meta
from app.modules.advocacy.models import (
    FormatEkspor,
    ModePrivasiEkspor,
    StatusAgendaParlemen,
    StatusAudiensi,
    StatusEkspor,
    StatusRekomendasiIsu,
)
from app.modules.aspirations.models import StatusAspirasi, StatusVerifikasi, UrgensiAspirasi
from app.modules.dashboard.service import DashboardService
from app.modules.rbac.service import AuthorizationContext
from app.modules.reports.analytics import AnalyticsCore
from app.modules.reports.exporters import (
    allocate_report_storage_key,
    build_export_filename,
    render_csv_file_sync,
    render_pdf_file_sync,
    render_xlsx_file_sync,
    resolve_private_report_target,
)
from app.modules.reports.repository import ReportsRepository
from app.modules.reports.schemas import (
    ActivityTypeFilter,
    ReportAppliedFilters,
    ReportCapabilitiesInfo,
    ReportExportRecordResponse,
    ReportExportRequest,
    ReportHistoryItem,
    ReportHistoryListResponse,
    ReportPeriodPreset,
    ReportPreviewResponse,
    ReportTablePayload,
    ReportType,
    ResolvedReportContext,
    SlaStatusFilter,
)
from app.modules.workflow.service import WorkflowService
from app.modules.workflow.transitions import ACTIVE_CASE_STATUSES

logger = get_logger(__name__)

_CONSISTENCY_NOTE = (
    "KPI, grafik, dan data tabel dihasilkan oleh AnalyticsCore dalam satu konteks UTC "
    "yang sama. Jika ada perubahan data di antara waktu preview dan permintaan ekspor berikutnya, "
    "dokumen ekspor mencerminkan kondisi data terkini saat generated_at ekspor."
)

_MEDIA_TYPES: Dict[FormatEkspor, str] = {
    FormatEkspor.PDF: "application/pdf",
    FormatEkspor.XLSX: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    FormatEkspor.CSV: "text/csv; charset=utf-8",
}

_CASE_STATUS_VALUES: FrozenSet[str] = frozenset(
    {s.value for s in ACTIVE_CASE_STATUSES} | {StatusAspirasi.SELESAI.value}
)
_ADVOCACY_STATUS_VALUES: FrozenSet[str] = frozenset(
    {s.value for s in StatusAudiensi} | {s.value for s in StatusAgendaParlemen}
)

_ALLOWED_FILTERS_BY_TYPE: Dict[ReportType, FrozenSet[str]] = {
    ReportType.REKAP_ASPIRASI: frozenset(
        {
            "kategori_id",
            "urgensi",
            "unit_tujuan",
            "status",
            "status_verifikasi",
            "fakultas_id",
            "lokasi_id",
        }
    ),
    ReportType.REKAP_KASUS: frozenset(
        {
            "kategori_id",
            "urgensi",
            "unit_tujuan",
            "status",
            "penanggung_jawab_id",
            "sla_status",
        }
    ),
    ReportType.KINERJA_SLA: frozenset(
        {
            "kategori_id",
            "urgensi",
            "unit_tujuan",
            "status",
            "penanggung_jawab_id",
            "sla_status",
        }
    ),
    ReportType.PEMETAAN_ISU: frozenset(
        {
            "kategori_id",
            "urgensi",
            "unit_tujuan",
            "fakultas_id",
            "lokasi_id",
            "recommendation_status",
        }
    ),
    ReportType.AKTIVITAS_ADVOKASI: frozenset(
        {
            "unit_tujuan",
            "status",
            "activity_type",
        }
    ),
}


@dataclass(frozen=True)
class ResolvedReportDownload:
    """Validated file download target and HTTP metadata for archived exports."""

    file_path: Path
    filename: str
    media_type: str


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _subtract_one_month(year: int, month: int) -> Tuple[int, int]:
    if month == 1:
        return year - 1, 12
    return year, month - 1


class ReportsService:
    """Service layer orchestrating filter validation, analytics preview, export & archive."""

    @staticmethod
    def _resolve_time_window(
        *,
        now_utc: datetime,
        preset_periode: ReportPeriodPreset,
        period: Optional[str],
        date_from: Optional[date],
        date_to: Optional[date],
    ) -> Tuple[
        str,
        str,
        Optional[datetime],
        Optional[datetime],
        Optional[str],
        Optional[datetime],
        Optional[datetime],
        Optional[date],
        Optional[date],
    ]:
        period_key, p_start, p_end = DashboardService._parse_period(period)
        has_custom_dates = date_from is not None or date_to is not None

        if period_key != "all" and preset_periode != ReportPeriodPreset.ALL:
            raise BadRequestException(
                message="Parameter period selain 'all' tidak dapat digabungkan dengan preset_periode non-all.",
                code="INVALID_FILTER_COMBINATION",
            )
        if period_key != "all" and has_custom_dates:
            raise BadRequestException(
                message="Kombinasi period selain 'all' tidak boleh digabungkan dengan date_from/date_to.",
                code="INVALID_FILTER_COMBINATION",
            )
        if preset_periode not in (ReportPeriodPreset.ALL, ReportPeriodPreset.CUSTOM) and has_custom_dates:
            raise BadRequestException(
                message="Preset periode selain 'custom' tidak boleh digabungkan dengan date_from/date_to.",
                code="INVALID_FILTER_COMBINATION",
            )
        if preset_periode == ReportPeriodPreset.CUSTOM and (date_from is None or date_to is None):
            raise BadRequestException(
                message="Preset periode 'custom' wajib menyertakan date_from dan date_to yang valid.",
                code="INVALID_DATE_RANGE",
            )
        if date_from is not None and date_to is not None and date_from > date_to:
            raise BadRequestException(
                message="Tanggal mulai tidak boleh melebihi tanggal akhir.",
                code="INVALID_DATE_RANGE",
            )

        # Case 1: Calendar `period` (`YYYY` or `YYYY-MM`)
        if period_key != "all":
            assert p_start is not None and p_end is not None
            if len(period_key) == 4:
                prev_year = int(period_key) - 1
                prev_start = datetime(prev_year, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
                prev_end = datetime(prev_year, 12, 31, 23, 59, 59, 999999, tzinfo=timezone.utc)
                return (
                    period_key,
                    f"Tahun {period_key} (UTC)",
                    p_start,
                    p_end,
                    f"Tahun {prev_year} (UTC)",
                    prev_start,
                    prev_end,
                    p_start.date(),
                    p_end.date(),
                )
            y, m = (int(x) for x in period_key.split("-"))
            py, pm = _subtract_one_month(y, m)
            p_last = calendar.monthrange(py, pm)[1]
            prev_start = datetime(py, pm, 1, 0, 0, 0, tzinfo=timezone.utc)
            prev_end = datetime(py, pm, p_last, 23, 59, 59, 999999, tzinfo=timezone.utc)
            return (
                period_key,
                f"Bulan {period_key} (UTC)",
                p_start,
                p_end,
                f"Bulan {py:04d}-{pm:02d} (UTC)",
                prev_start,
                prev_end,
                p_start.date(),
                p_end.date(),
            )

        # Case 2: Preset `all` optionally combined with custom partial/full date_from/date_to
        today = now_utc.date()
        if preset_periode == ReportPeriodPreset.ALL:
            if not has_custom_dates:
                return "all", "Seluruh Periode (UTC)", None, None, None, None, None, None, None
            start_utc = (
                datetime.combine(date_from, time.min, tzinfo=timezone.utc)
                if date_from is not None
                else None
            )
            end_utc = (
                datetime.combine(date_to, time.max, tzinfo=timezone.utc)
                if date_to is not None
                else None
            )
            prev_label = prev_start = prev_end = None
            if date_from is not None and date_to is not None:
                days_span = (date_to - date_from).days + 1
                prev_end_date = date_from - timedelta(days=1)
                prev_start_date = prev_end_date - timedelta(days=days_span - 1)
                prev_start = datetime.combine(prev_start_date, time.min, tzinfo=timezone.utc)
                prev_end = datetime.combine(prev_end_date, time.max, tzinfo=timezone.utc)
                prev_label = f"{prev_start_date.isoformat()} s.d. {prev_end_date.isoformat()} (UTC)"
            label = f"{date_from.isoformat() if date_from else '...'} s.d. {date_to.isoformat() if date_to else '...'} (UTC)"
            return "custom", label, start_utc, end_utc, prev_label, prev_start, prev_end, date_from, date_to

        if preset_periode == ReportPeriodPreset.CUSTOM:
            assert date_from is not None and date_to is not None
            start_utc = datetime.combine(date_from, time.min, tzinfo=timezone.utc)
            end_utc = datetime.combine(date_to, time.max, tzinfo=timezone.utc)
            days_span = (date_to - date_from).days + 1
            prev_end_date = date_from - timedelta(days=1)
            prev_start_date = prev_end_date - timedelta(days=days_span - 1)
            prev_start = datetime.combine(prev_start_date, time.min, tzinfo=timezone.utc)
            prev_end = datetime.combine(prev_end_date, time.max, tzinfo=timezone.utc)
            return (
                "custom",
                f"{date_from.isoformat()} s.d. {date_to.isoformat()} (UTC)",
                start_utc,
                end_utc,
                f"{prev_start_date.isoformat()} s.d. {prev_end_date.isoformat()} (UTC)",
                prev_start,
                prev_end,
                date_from,
                date_to,
            )

        if preset_periode in (ReportPeriodPreset.DAYS_7, ReportPeriodPreset.DAYS_30, ReportPeriodPreset.DAYS_90):
            days_map = {
                ReportPeriodPreset.DAYS_7: 7,
                ReportPeriodPreset.DAYS_30: 30,
                ReportPeriodPreset.DAYS_90: 90,
            }
            n_days = days_map[preset_periode]
            start_date = today - timedelta(days=n_days - 1)
            start_utc = datetime.combine(start_date, time.min, tzinfo=timezone.utc)
            end_utc = now_utc
            prev_end_date = start_date - timedelta(days=1)
            prev_start_date = prev_end_date - timedelta(days=n_days - 1)
            prev_start = datetime.combine(prev_start_date, time.min, tzinfo=timezone.utc)
            prev_end = datetime.combine(prev_end_date, time.max, tzinfo=timezone.utc)
            return (
                preset_periode.value,
                f"{n_days} Hari Terakhir ({start_date.isoformat()} s.d. {today.isoformat()} UTC)",
                start_utc,
                end_utc,
                f"{n_days} Hari Sebelumnya ({prev_start_date.isoformat()} s.d. {prev_end_date.isoformat()} UTC)",
                prev_start,
                prev_end,
                start_date,
                today,
            )

        if preset_periode == ReportPeriodPreset.THIS_MONTH:
            start_date = date(today.year, today.month, 1)
            start_utc = datetime.combine(start_date, time.min, tzinfo=timezone.utc)
            py, pm = _subtract_one_month(today.year, today.month)
            p_last = calendar.monthrange(py, pm)[1]
            prev_start = datetime(py, pm, 1, 0, 0, 0, tzinfo=timezone.utc)
            prev_end = datetime(py, pm, p_last, 23, 59, 59, 999999, tzinfo=timezone.utc)
            return (
                "this_month",
                f"Bulan Ini ({today.year:04d}-{today.month:02d} UTC)",
                start_utc,
                now_utc,
                f"Bulan Sebelumnya ({py:04d}-{pm:02d} UTC)",
                prev_start,
                prev_end,
                start_date,
                today,
            )

        # ReportPeriodPreset.THIS_YEAR
        start_date = date(today.year, 1, 1)
        start_utc = datetime.combine(start_date, time.min, tzinfo=timezone.utc)
        prev_year = today.year - 1
        prev_start = datetime(prev_year, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
        prev_end = datetime(prev_year, 12, 31, 23, 59, 59, 999999, tzinfo=timezone.utc)
        return (
            "this_year",
            f"Tahun Ini ({today.year:04d} UTC)",
            start_utc,
            now_utc,
            f"Tahun Sebelumnya ({prev_year:04d} UTC)",
            prev_start,
            prev_end,
            start_date,
            today,
        )

    @classmethod
    def resolve_context(
        cls,
        *,
        report_type: ReportType,
        privacy_mode: ModePrivasiEkspor = ModePrivasiEkspor.STANDAR_KELEMBAGAAN,
        preset_periode: ReportPeriodPreset = ReportPeriodPreset.ALL,
        period: Optional[str] = "all",
        date_from: Optional[date] = None,
        date_to: Optional[date] = None,
        kategori_id: Optional[int] = None,
        urgensi: Optional[str] = None,
        unit_tujuan: Optional[str] = None,
        status: Optional[str] = None,
        status_verifikasi: Optional[str] = None,
        fakultas_id: Optional[int] = None,
        lokasi_id: Optional[int] = None,
        penanggung_jawab_id: Optional[int] = None,
        sla_status: Optional[SlaStatusFilter] = None,
        activity_type: Optional[ActivityTypeFilter] = None,
        recommendation_status: Optional[str] = None,
        _resolved_unit_id: Optional[int] = None,
        _resolved_unit_label: Optional[str] = None,
        _resolved_unit_names: tuple[str, ...] = (),
        _skip_sync_unit_parse: bool = False,
    ) -> ResolvedReportContext:
        allowed_filters = _ALLOWED_FILTERS_BY_TYPE[report_type]
        supplied_filters = {
            "kategori_id": kategori_id,
            "urgensi": urgensi if (urgensi and urgensi.strip().lower() != "all") else None,
            "unit_tujuan": unit_tujuan if (unit_tujuan and unit_tujuan.strip().lower() != "all") else None,
            "status": status if (status and status.strip().lower() != "all") else None,
            "status_verifikasi": (
                status_verifikasi
                if (status_verifikasi and status_verifikasi.strip().lower() != "all")
                else None
            ),
            "fakultas_id": fakultas_id,
            "lokasi_id": lokasi_id,
            "penanggung_jawab_id": penanggung_jawab_id,
            "sla_status": sla_status,
            "activity_type": activity_type,
            "recommendation_status": (
                recommendation_status
                if (recommendation_status and recommendation_status.strip().lower() != "all")
                else None
            ),
        }
        disallowed = [
            key
            for key, val in supplied_filters.items()
            if val is not None and key not in allowed_filters
        ]
        if disallowed:
            raise BadRequestException(
                message=(
                    f"Filter {', '.join(sorted(disallowed))} tidak relevan untuk jenis laporan "
                    f"'{report_type.value}'."
                ),
                code="INVALID_FILTER_FOR_REPORT_TYPE",
                details={"report_type": report_type.value, "invalid_filters": sorted(disallowed)},
            )

        now_utc = datetime.now(timezone.utc)
        (
            period_key,
            period_label,
            start_utc,
            end_utc,
            prev_label,
            prev_start,
            prev_end,
            eff_start_date,
            eff_end_date,
        ) = cls._resolve_time_window(
            now_utc=now_utc,
            preset_periode=preset_periode,
            period=period,
            date_from=date_from,
            date_to=date_to,
        )

        parsed_urg = WorkflowService._parse_enum_filter(
            urgensi, UrgensiAspirasi, "INVALID_URGENCY_FILTER", "urgensi"
        )
        if _skip_sync_unit_parse:
            parsed_unit = _resolved_unit_label
            resolved_unit_id = _resolved_unit_id
            resolved_unit_names = _resolved_unit_names
        else:
            parsed_unit = WorkflowService._parse_unit_filter(unit_tujuan)
            resolved_unit_id = None
            resolved_unit_names = (parsed_unit.lower(),) if parsed_unit else ()
        parsed_verif = WorkflowService._parse_enum_filter(
            status_verifikasi,
            StatusVerifikasi,
            "INVALID_VERIFICATION_STATUS_FILTER",
            "status_verifikasi",
        )
        parsed_rec_status = WorkflowService._parse_enum_filter(
            recommendation_status,
            StatusRekomendasiIsu,
            "INVALID_RECOMMENDATION_STATUS_FILTER",
            "recommendation_status",
        )

        parsed_status_str: Optional[str] = None
        if supplied_filters["status"] is not None:
            raw_st = supplied_filters["status"].strip()
            if report_type in (ReportType.REKAP_KASUS, ReportType.KINERJA_SLA):
                if raw_st not in _CASE_STATUS_VALUES:
                    raise BadRequestException(
                        message=(
                            f"Filter status '{raw_st}' tidak valid untuk laporan kasus. "
                            f"Pilihan: {', '.join(sorted(_CASE_STATUS_VALUES))}."
                        ),
                        code="INVALID_STATUS_FILTER",
                    )
                parsed_status_str = raw_st
            elif report_type == ReportType.AKTIVITAS_ADVOKASI:
                if raw_st not in _ADVOCACY_STATUS_VALUES:
                    raise BadRequestException(
                        message=(
                            f"Filter status '{raw_st}' tidak valid untuk aktivitas advokasi. "
                            f"Pilihan: {', '.join(sorted(_ADVOCACY_STATUS_VALUES))}."
                        ),
                        code="INVALID_STATUS_FILTER",
                    )
                parsed_status_str = raw_st
            else:
                parsed_st_enum = WorkflowService._parse_enum_filter(
                    raw_st, StatusAspirasi, "INVALID_STATUS_FILTER", "status"
                )
                parsed_status_str = parsed_st_enum.value if parsed_st_enum is not None else None

        # Business rule §17.D: `pemetaan-isu` MUST always enforce `standar-kelembagaan`
        effective_privacy = privacy_mode
        privacy_reason: Optional[str] = None
        if report_type == ReportType.PEMETAAN_ISU and privacy_mode != ModePrivasiEkspor.STANDAR_KELEMBAGAAN:
            effective_privacy = ModePrivasiEkspor.STANDAR_KELEMBAGAAN
            privacy_reason = (
                "Laporan pemetaan-isu selalu memaksa mode privasi standar-kelembagaan (bebas PII)."
            )

        return ResolvedReportContext(
            report_type=report_type,
            preset_periode=preset_periode,
            period=period_key,
            period_label=period_label,
            generated_at_utc=now_utc,
            period_start_utc=start_utc,
            period_end_utc=end_utc,
            previous_period_label=prev_label,
            previous_start_utc=prev_start,
            previous_end_utc=prev_end,
            requested_privacy_mode=privacy_mode,
            effective_privacy_mode=effective_privacy,
            privacy_enforced_reason=privacy_reason,
            kategori_id=kategori_id,
            urgensi=parsed_urg.value if parsed_urg is not None else None,
            unit_tujuan=parsed_unit,
            status=parsed_status_str,
            status_verifikasi=parsed_verif.value if parsed_verif is not None else None,
            fakultas_id=fakultas_id,
            lokasi_id=lokasi_id,
            penanggung_jawab_id=penanggung_jawab_id,
            sla_status=sla_status,
            activity_type=activity_type,
            recommendation_status=(
                parsed_rec_status.value if parsed_rec_status is not None else None
            ),
            date_from=eff_start_date,
            date_to=eff_end_date,
            max_rows_tabular=int(settings.REPORT_MAX_ROWS_TABULAR),
            max_rows_pdf=int(settings.REPORT_MAX_ROWS_PDF),
            unit_tujuan_id=resolved_unit_id,
            unit_tujuan_match_names=resolved_unit_names,
        )

    @classmethod
    async def resolve_context_async(
        cls,
        session: AsyncSession,
        *,
        report_type: ReportType,
        privacy_mode: ModePrivasiEkspor = ModePrivasiEkspor.STANDAR_KELEMBAGAAN,
        preset_periode: ReportPeriodPreset = ReportPeriodPreset.ALL,
        period: Optional[str] = "all",
        date_from: Optional[date] = None,
        date_to: Optional[date] = None,
        kategori_id: Optional[int] = None,
        urgensi: Optional[str] = None,
        unit_tujuan: Optional[str] = None,
        status: Optional[str] = None,
        status_verifikasi: Optional[str] = None,
        fakultas_id: Optional[int] = None,
        lokasi_id: Optional[int] = None,
        penanggung_jawab_id: Optional[int] = None,
        sla_status: Optional[SlaStatusFilter] = None,
        activity_type: Optional[ActivityTypeFilter] = None,
        recommendation_status: Optional[str] = None,
    ) -> ResolvedReportContext:
        raw_unit = unit_tujuan if (unit_tujuan and unit_tujuan.strip().lower() != "all") else None
        spec = None
        if raw_unit is not None and "unit_tujuan" in _ALLOWED_FILTERS_BY_TYPE[report_type]:
            spec = await WorkflowService._resolve_unit_filter_async(session, raw_unit)
        return cls.resolve_context(
            report_type=report_type,
            privacy_mode=privacy_mode,
            preset_periode=preset_periode,
            period=period,
            date_from=date_from,
            date_to=date_to,
            kategori_id=kategori_id,
            urgensi=urgensi,
            unit_tujuan=unit_tujuan,
            status=status,
            status_verifikasi=status_verifikasi,
            fakultas_id=fakultas_id,
            lokasi_id=lokasi_id,
            penanggung_jawab_id=penanggung_jawab_id,
            sla_status=sla_status,
            activity_type=activity_type,
            recommendation_status=recommendation_status,
            _resolved_unit_id=spec.unit_tujuan_id if spec else None,
            _resolved_unit_label=spec.label if spec else None,
            _resolved_unit_names=spec.match_names if spec else (),
            _skip_sync_unit_parse=True,
        )

    @classmethod
    async def get_preview(
        cls,
        session: AsyncSession,
        *,
        ctx: ResolvedReportContext,
        page: int = 1,
        limit: int = 20,
    ) -> ReportPreviewResponse:
        compiled = await AnalyticsCore.compile_analytics(session, ctx)
        raw_rows, total_items = await ReportsRepository.fetch_table_page(
            session,
            ctx,
            page=page,
            limit=limit,
        )
        formatted_items = AnalyticsCore.format_rows(ctx, raw_rows)

        return ReportPreviewResponse(
            report_type=ctx.report_type.value,
            title=compiled.title,
            description=compiled.description,
            generated_at=ctx.generated_at_utc,
            filters=ReportAppliedFilters(
                report_type=ctx.report_type.value,
                preset_periode=ctx.preset_periode.value,
                period=ctx.period,
                period_label=ctx.period_label,
                date_from=ctx.date_from.isoformat() if ctx.date_from else None,
                date_to=ctx.date_to.isoformat() if ctx.date_to else None,
                kategori_id=ctx.kategori_id,
                urgensi=ctx.urgensi,
                unit_tujuan=ctx.unit_tujuan,
                status=ctx.status,
                status_verifikasi=ctx.status_verifikasi,
                fakultas_id=ctx.fakultas_id,
                lokasi_id=ctx.lokasi_id,
                penanggung_jawab_id=ctx.penanggung_jawab_id,
                sla_status=ctx.sla_status.value if ctx.sla_status else None,
                activity_type=ctx.activity_type.value if ctx.activity_type else None,
                recommendation_status=ctx.recommendation_status,
                requested_privacy_mode=ctx.requested_privacy_mode.value,
                effective_privacy_mode=ctx.effective_privacy_mode.value,
                privacy_enforced_reason=ctx.privacy_enforced_reason,
            ),
            summary=compiled.summary,
            kpis=compiled.kpis,
            charts=compiled.charts,
            table=ReportTablePayload(
                columns=compiled.columns,
                data=formatted_items,
                meta=build_pagination_meta(page, limit, total_items),
            ),
            capabilities=ReportCapabilitiesInfo(
                max_rows_tabular=ctx.max_rows_tabular,
                max_rows_pdf=ctx.max_rows_pdf,
                export_ttl_hours=int(settings.REPORT_EXPORT_TTL_HOURS),
                consistency_note=_CONSISTENCY_NOTE,
            ),
        )

    @classmethod
    async def generate_export(
        cls,
        session: AsyncSession,
        *,
        actor_ctx: AuthorizationContext,
        report_type: ReportType,
        payload: ReportExportRequest,
    ) -> ReportExportRecordResponse:
        ctx = await cls.resolve_context_async(
            session,
            report_type=report_type,
            privacy_mode=payload.privacy_mode,
            preset_periode=payload.preset_periode,
            period=payload.period,
            date_from=payload.date_from,
            date_to=payload.date_to,
            kategori_id=payload.kategori_id,
            urgensi=payload.urgensi,
            unit_tujuan=payload.unit_tujuan,
            status=payload.status,
            status_verifikasi=payload.status_verifikasi,
            fakultas_id=payload.fakultas_id,
            lokasi_id=payload.lokasi_id,
            penanggung_jawab_id=payload.penanggung_jawab_id,
            sla_status=payload.sla_status,
            activity_type=payload.activity_type,
            recommendation_status=payload.recommendation_status,
        )

        actor_id = int(actor_ctx.user.id)
        actor_name = str(actor_ctx.user.nama)
        max_rows = ctx.max_rows_pdf if payload.format == FormatEkspor.PDF else ctx.max_rows_tabular
        total_rows = await ReportsRepository.count_export_rows(session, ctx)
        if total_rows > max_rows:
            raise BadRequestException(
                message=(
                    f"Jumlah data ekspor ({total_rows} baris) melebihi batas maksimum untuk format "
                    f"{payload.format.value.upper()} ({max_rows} baris). Persempit filter periode atau kategori."
                ),
                code="EXPORT_ROW_LIMIT_EXCEEDED",
                details={
                    "format": payload.format.value,
                    "max_rows": max_rows,
                    "actual_rows": total_rows,
                },
            )

        compiled = await AnalyticsCore.compile_analytics(session, ctx)
        raw_rows = []
        async for batch in ReportsRepository.iter_export_rows_batched(
            session,
            ctx,
            batch_size=int(settings.REPORT_FETCH_BATCH_SIZE),
        ):
            raw_rows.extend(batch)
        formatted_rows = AnalyticsCore.format_rows(ctx, raw_rows)

        nomor_dokumen = f"DOC-K1-{ctx.generated_at_utc:%Y%m%d}-{secrets.token_hex(4).upper()}"
        nama_file = build_export_filename(ctx, payload.format)
        storage_key = allocate_report_storage_key(payload.format)
        target_path = resolve_private_report_target(storage_key)
        expires_at = ctx.generated_at_utc + timedelta(hours=int(settings.REPORT_EXPORT_TTL_HOURS))

        try:
            if payload.format == FormatEkspor.CSV:
                await asyncio.to_thread(
                    render_csv_file_sync,
                    target_path=target_path,
                    ctx=ctx,
                    analytics=compiled,
                    rows=formatted_rows,
                )
            elif payload.format == FormatEkspor.XLSX:
                await asyncio.to_thread(
                    render_xlsx_file_sync,
                    target_path=target_path,
                    ctx=ctx,
                    analytics=compiled,
                    rows=formatted_rows,
                    nomor_dokumen=nomor_dokumen,
                )
            else:
                await asyncio.to_thread(
                    render_pdf_file_sync,
                    target_path=target_path,
                    ctx=ctx,
                    analytics=compiled,
                    rows=formatted_rows,
                    nomor_dokumen=nomor_dokumen,
                )
        except Exception as exc:
            target_path.unlink(missing_ok=True)
            await session.rollback()
            await ReportsRepository.create_export_record(
                session,
                nomor_dokumen=nomor_dokumen,
                pengguna_id=actor_id,
                jenis_laporan=ctx.report_type.value,
                export_format=payload.format,
                mode_privasi=ctx.effective_privacy_mode,
                label_periode=ctx.period_label,
                preset_periode=ctx.preset_periode.value,
                tanggal_mulai=ctx.date_from,
                tanggal_selesai=ctx.date_to,
                ringkasan_filter=ctx.to_filter_summary_str(),
                jumlah_record=len(formatted_rows),
                nama_file=nama_file,
                storage_key=None,
                expires_at=None,
                status_ekspor=StatusEkspor.GAGAL,
            )
            await session.commit()
            logger.error(
                "Report export generation failed (report_type=%s, format=%s, doc=%s, actor_id=%s, exc=%s)",
                ctx.report_type.value,
                payload.format.value,
                nomor_dokumen,
                actor_id,
                type(exc).__name__,
            )
            raise AppException(
                message="Gagal menghasilkan dokumen laporan. Percobaan gagal telah dicatat pada riwayat ekspor.",
                status_code=500,
                code="REPORT_EXPORT_FAILED",
                details={"nomor_dokumen": nomor_dokumen},
            ) from exc

        record = await ReportsRepository.create_export_record(
            session,
            nomor_dokumen=nomor_dokumen,
            pengguna_id=actor_id,
            jenis_laporan=ctx.report_type.value,
            export_format=payload.format,
            mode_privasi=ctx.effective_privacy_mode,
            label_periode=ctx.period_label,
            preset_periode=ctx.preset_periode.value,
            tanggal_mulai=ctx.date_from,
            tanggal_selesai=ctx.date_to,
            ringkasan_filter=ctx.to_filter_summary_str(),
            jumlah_record=len(formatted_rows),
            nama_file=nama_file,
            storage_key=storage_key,
            expires_at=expires_at,
            status_ekspor=StatusEkspor.BERHASIL,
        )
        await session.commit()
        await session.refresh(record)

        logger.info(
            "Report export created (export_id=%s, doc=%s, report_type=%s, format=%s, privacy=%s, rows=%s, actor_id=%s)",
            record.id,
            record.nomor_dokumen,
            record.jenis_laporan,
            record.format.value,
            record.mode_privasi.value,
            record.jumlah_record,
            actor_id,
        )

        return ReportExportRecordResponse(
            id=int(record.id),
            nomor_dokumen=record.nomor_dokumen,
            jenis_laporan=record.jenis_laporan,
            format=record.format.value,
            mode_privasi=record.mode_privasi.value,
            label_periode=record.label_periode,
            preset_periode=record.preset_periode,
            tanggal_mulai=record.tanggal_mulai.isoformat() if record.tanggal_mulai else None,
            tanggal_selesai=record.tanggal_selesai.isoformat() if record.tanggal_selesai else None,
            ringkasan_filter=record.ringkasan_filter,
            jumlah_record=int(record.jumlah_record),
            nama_file=record.nama_file,
            status=record.status.value,
            created_at=_ensure_utc(record.created_at),
            expires_at=_ensure_utc(record.expires_at) if record.expires_at else None,
            download_url=f"{settings.API_V1_STR}/dashboard/reports/{record.id}/download",
            actor_id=record.pengguna_id,
            actor_name=actor_name,
            consistency_note=_CONSISTENCY_NOTE,
        )

    @staticmethod
    async def list_export_history(
        session: AsyncSession,
        *,
        actor_ctx: AuthorizationContext,
        search: Optional[str] = None,
        jenis_laporan: Optional[ReportType] = None,
        preset_periode: Optional[str] = None,
        export_format: Optional[FormatEkspor] = None,
        status_ekspor: Optional[StatusEkspor] = None,
        page: int = 1,
        limit: int = 20,
    ) -> ReportHistoryListResponse:
        now_utc = datetime.now(timezone.utc)
        rows, total_items = await ReportsRepository.list_export_history(
            session,
            search=search,
            jenis_laporan=jenis_laporan.value if jenis_laporan else None,
            preset_periode=preset_periode.strip() if (preset_periode and preset_periode.strip() != "all") else None,
            export_format=export_format,
            status_ekspor=status_ekspor,
            page=page,
            limit=limit,
        )
        items = []
        for rec, actor_name in rows:
            exp_utc = _ensure_utc(rec.expires_at) if rec.expires_at is not None else None
            is_expired = bool(exp_utc is not None and now_utc > exp_utc)
            owner_allowed = (
                rec.mode_privasi != ModePrivasiEkspor.AUDIT_INTERNAL
                or rec.pengguna_id == actor_ctx.user.id
            )
            can_download = (
                rec.status == StatusEkspor.BERHASIL
                and bool(rec.storage_key)
                and not is_expired
                and owner_allowed
            )
            items.append(
                ReportHistoryItem(
                    id=int(rec.id),
                    nomor_dokumen=rec.nomor_dokumen,
                    jenis_laporan=rec.jenis_laporan,
                    format=rec.format.value,
                    mode_privasi=rec.mode_privasi.value,
                    label_periode=rec.label_periode,
                    preset_periode=rec.preset_periode,
                    tanggal_mulai=rec.tanggal_mulai.isoformat() if rec.tanggal_mulai else None,
                    tanggal_selesai=rec.tanggal_selesai.isoformat() if rec.tanggal_selesai else None,
                    ringkasan_filter=rec.ringkasan_filter,
                    jumlah_record=int(rec.jumlah_record),
                    nama_file=rec.nama_file,
                    status=rec.status.value,
                    created_at=_ensure_utc(rec.created_at),
                    expires_at=exp_utc,
                    is_expired=is_expired,
                    can_download=can_download,
                    download_url=(
                        f"{settings.API_V1_STR}/dashboard/reports/{rec.id}/download"
                        if can_download
                        else None
                    ),
                    actor_id=rec.pengguna_id,
                    actor_name=actor_name,
                )
            )
        return ReportHistoryListResponse(
            data=items,
            meta=build_pagination_meta(page, limit, total_items),
        )

    @staticmethod
    async def resolve_export_download(
        session: AsyncSession,
        *,
        actor_ctx: AuthorizationContext,
        export_id: int,
    ) -> ResolvedReportDownload:
        found = await ReportsRepository.get_export_record_by_id(session, export_id)
        if found is None:
            raise NotFoundException(
                message="Riwayat ekspor laporan tidak ditemukan.",
                code="REPORT_EXPORT_NOT_FOUND",
            )
        record, _ = found

        if (
            record.mode_privasi == ModePrivasiEkspor.AUDIT_INTERNAL
            and record.pengguna_id != actor_ctx.user.id
        ):
            raise ForbiddenException(
                message="Dokumen laporan mode audit-internal hanya dapat diunduh oleh pembuat ekspor.",
                code="FORBIDDEN_REPORT_OWNER",
            )

        if record.status != StatusEkspor.BERHASIL or not record.storage_key:
            raise NotFoundException(
                message="Berkas laporan tidak tersedia untuk diunduh.",
                code="REPORT_FILE_NOT_FOUND",
            )

        try:
            target_path = resolve_private_report_target(record.storage_key)
        except ValueError as exc:
            raise NotFoundException(
                message="Berkas laporan tidak valid.",
                code="REPORT_FILE_NOT_FOUND",
            ) from exc

        now_utc = datetime.now(timezone.utc)
        if record.expires_at is not None and now_utc > _ensure_utc(record.expires_at):
            await asyncio.to_thread(target_path.unlink, missing_ok=True)
            raise AppException(
                message="Tautan unduhan laporan telah kedaluwarsa. Silakan lakukan ekspor ulang.",
                status_code=410,
                code="REPORT_EXPORT_EXPIRED",
            )

        if not await asyncio.to_thread(target_path.is_file):
            raise NotFoundException(
                message="Berkas laporan tidak ditemukan di penyimpanan privat.",
                code="REPORT_FILE_NOT_FOUND",
            )

        return ResolvedReportDownload(
            file_path=target_path,
            filename=record.nama_file,
            media_type=_MEDIA_TYPES[record.format],
        )
