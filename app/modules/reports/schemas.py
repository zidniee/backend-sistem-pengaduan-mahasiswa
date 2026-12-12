"""Pydantic schemas and immutable context definitions for Reporting & Analytics."""

from dataclasses import dataclass
from datetime import date, datetime
import enum
from typing import Any, Dict, List, Optional, Tuple

from pydantic import BaseModel, Field

from app.core.response import PaginationMeta
from app.modules.advocacy.models import FormatEkspor, ModePrivasiEkspor


class ReportType(str, enum.Enum):
    """Canonical institutional report types for Commission I DPM UMS."""

    REKAP_ASPIRASI = "rekap-aspirasi"
    REKAP_KASUS = "rekap-kasus"
    KINERJA_SLA = "kinerja-sla"
    PEMETAAN_ISU = "pemetaan-isu"
    AKTIVITAS_ADVOKASI = "aktivitas-advokasi"


class ReportPeriodPreset(str, enum.Enum):
    """Supported UTC date range presets for reporting analytics and exports."""

    ALL = "all"
    DAYS_7 = "7d"
    DAYS_30 = "30d"
    DAYS_90 = "90d"
    THIS_MONTH = "this_month"
    THIS_YEAR = "this_year"
    CUSTOM = "custom"


class SlaStatusFilter(str, enum.Enum):
    """Valid SLA compliance filters for case-scoped reports."""

    SESUAI_SLA = "sesuai_sla"
    MELEWATI_SLA = "melewati_sla"
    DALAM_BATAS = "dalam_batas"


class ActivityTypeFilter(str, enum.Enum):
    """Valid activity sub-type filters for `aktivitas-advokasi`."""

    ALL = "all"
    AUDIENSI = "audiensi"
    AGENDA = "agenda"


@dataclass(frozen=True)
class ResolvedReportContext:
    """Single source of truth holding validated filters, UTC bounds, and limits."""

    report_type: ReportType
    preset_periode: ReportPeriodPreset
    period: str
    period_label: str
    generated_at_utc: datetime
    period_start_utc: Optional[datetime]
    period_end_utc: Optional[datetime]
    previous_period_label: Optional[str]
    previous_start_utc: Optional[datetime]
    previous_end_utc: Optional[datetime]
    requested_privacy_mode: ModePrivasiEkspor
    effective_privacy_mode: ModePrivasiEkspor
    privacy_enforced_reason: Optional[str]
    kategori_id: Optional[int]
    urgensi: Optional[str]
    unit_tujuan: Optional[str]
    status: Optional[str]
    status_verifikasi: Optional[str]
    fakultas_id: Optional[int]
    lokasi_id: Optional[int]
    penanggung_jawab_id: Optional[int]
    sla_status: Optional[SlaStatusFilter]
    activity_type: Optional[ActivityTypeFilter]
    recommendation_status: Optional[str]
    date_from: Optional[date]
    date_to: Optional[date]
    max_rows_tabular: int
    max_rows_pdf: int
    unit_tujuan_id: Optional[int] = None
    unit_tujuan_match_names: Tuple[str, ...] = ()

    def to_filter_summary_str(self) -> str:
        """Build a concise privacy-safe filter summary string for audit storage."""
        parts = [f"type={self.report_type.value}", f"preset={self.preset_periode.value}"]
        if self.period != "all":
            parts.append(f"period={self.period}")
        if self.date_from is not None:
            parts.append(f"date_from={self.date_from.isoformat()}")
        if self.date_to is not None:
            parts.append(f"date_to={self.date_to.isoformat()}")
        if self.kategori_id is not None:
            parts.append(f"kategori_id={self.kategori_id}")
        if self.urgensi is not None:
            parts.append(f"urgensi={self.urgensi}")
        if self.unit_tujuan is not None:
            parts.append(f"unit_tujuan={self.unit_tujuan}")
        if self.status is not None:
            parts.append(f"status={self.status}")
        if self.status_verifikasi is not None:
            parts.append(f"status_verifikasi={self.status_verifikasi}")
        if self.fakultas_id is not None:
            parts.append(f"fakultas_id={self.fakultas_id}")
        if self.lokasi_id is not None:
            parts.append(f"lokasi_id={self.lokasi_id}")
        if self.penanggung_jawab_id is not None:
            parts.append(f"penanggung_jawab_id={self.penanggung_jawab_id}")
        if self.sla_status is not None:
            parts.append(f"sla_status={self.sla_status.value}")
        if self.activity_type is not None and self.activity_type != ActivityTypeFilter.ALL:
            parts.append(f"activity_type={self.activity_type.value}")
        if self.recommendation_status is not None:
            parts.append(f"recommendation_status={self.recommendation_status}")
        parts.append(f"privacy={self.effective_privacy_mode.value}")
        return "; ".join(parts)


class ReportAppliedFilters(BaseModel):
    """Echoed normalized filters and effective privacy settings applied to analytics/export."""

    report_type: str
    preset_periode: str
    period: str
    period_label: str
    date_from: Optional[str] = None
    date_to: Optional[str] = None
    kategori_id: Optional[int] = None
    urgensi: Optional[str] = None
    unit_tujuan: Optional[str] = None
    status: Optional[str] = None
    status_verifikasi: Optional[str] = None
    fakultas_id: Optional[int] = None
    lokasi_id: Optional[int] = None
    penanggung_jawab_id: Optional[int] = None
    sla_status: Optional[str] = None
    activity_type: Optional[str] = None
    recommendation_status: Optional[str] = None
    requested_privacy_mode: str
    effective_privacy_mode: str
    privacy_enforced_reason: Optional[str] = None


class ReportKpiComparison(BaseModel):
    """Previous-period numeric comparison metadata for bounded time ranges."""

    previous_period_label: str
    previous_value: Optional[float] = None
    delta: Optional[float] = None
    delta_percent: Optional[float] = None


class ReportKpiItem(BaseModel):
    """Quantitative KPI card item with explicit formula provenance."""

    key: str
    label: str
    value: Optional[float] = None
    display_text: Optional[str] = None
    unit: str
    available: bool = True
    formula: str
    numerator: Optional[int] = None
    denominator: Optional[int] = None
    excluded_count: Optional[int] = None
    comparison: Optional[ReportKpiComparison] = None


class ReportChartSeries(BaseModel):
    """Series descriptor inside a chart payload."""

    key: str
    label: str


class ReportChartItem(BaseModel):
    """Aggregated chart dataset ready for frontend visualization and export summaries."""

    key: str
    title: str
    type: str = Field(..., description="Chart visualization hint: line | bar | pie")
    description: str
    x_key: str
    series: List[ReportChartSeries]
    data: List[Dict[str, Any]] = Field(default_factory=list)


class ReportTableColumn(BaseModel):
    """Explicit column metadata matching both preview tables and exported spreadsheets."""

    key: str
    label: str
    data_type: str = "string"


class ReportTablePayload(BaseModel):
    """Paginated detail table block aligned with standardized `PaginationMeta`."""

    columns: List[ReportTableColumn]
    data: List[Dict[str, Any]] = Field(default_factory=list)
    meta: PaginationMeta


class ReportCapabilitiesInfo(BaseModel):
    """Explicit dataset bounds, row limits, and temporal consistency guarantees."""

    max_rows_tabular: int
    max_rows_pdf: int
    unit_tujuan_id: Optional[int] = None
    unit_tujuan_match_names: Tuple[str, ...] = ()
    export_ttl_hours: int
    consistency_note: str


class ReportPreviewResponse(BaseModel):
    """Unified preview/analytics response ensuring KPI, charts, and table consistency."""

    report_type: str
    title: str
    description: str
    generated_at: datetime
    filters: ReportAppliedFilters
    summary: Dict[str, Any]
    kpis: List[ReportKpiItem]
    charts: List[ReportChartItem]
    table: ReportTablePayload
    capabilities: ReportCapabilitiesInfo


class ReportExportRequest(BaseModel):
    """Request body for generating an official PDF, XLSX, or CSV report export."""

    format: FormatEkspor
    privacy_mode: ModePrivasiEkspor = ModePrivasiEkspor.STANDAR_KELEMBAGAAN
    preset_periode: ReportPeriodPreset = ReportPeriodPreset.ALL
    period: str = Field("all", max_length=16)
    date_from: Optional[date] = None
    date_to: Optional[date] = None
    kategori_id: Optional[int] = Field(None, ge=1)
    urgensi: Optional[str] = Field(None, max_length=30)
    unit_tujuan: Optional[str] = Field(None, max_length=150)
    status: Optional[str] = Field(None, max_length=50)
    status_verifikasi: Optional[str] = Field(None, max_length=40)
    fakultas_id: Optional[int] = Field(None, ge=1)
    lokasi_id: Optional[int] = Field(None, ge=1)
    penanggung_jawab_id: Optional[int] = Field(None, ge=1)
    sla_status: Optional[SlaStatusFilter] = None
    activity_type: Optional[ActivityTypeFilter] = None
    recommendation_status: Optional[str] = Field(None, max_length=50)


class ReportExportRecordResponse(BaseModel):
    """Export audit metadata returned after generating a downloadable report artifact."""

    id: int
    nomor_dokumen: str
    jenis_laporan: str
    format: str
    mode_privasi: str
    label_periode: str
    preset_periode: str
    tanggal_mulai: Optional[str] = None
    tanggal_selesai: Optional[str] = None
    ringkasan_filter: Optional[str] = None
    jumlah_record: int
    nama_file: str
    status: str
    created_at: datetime
    expires_at: Optional[datetime] = None
    download_url: Optional[str] = None
    actor_id: Optional[int] = None
    actor_name: Optional[str] = None
    consistency_note: str


class ReportHistoryItem(BaseModel):
    """Single audit entry from `riwayat_ekspor` without exposing internal storage keys."""

    id: int
    nomor_dokumen: str
    jenis_laporan: str
    format: str
    mode_privasi: str
    label_periode: str
    preset_periode: str
    tanggal_mulai: Optional[str] = None
    tanggal_selesai: Optional[str] = None
    ringkasan_filter: Optional[str] = None
    jumlah_record: int
    nama_file: str
    status: str
    created_at: datetime
    expires_at: Optional[datetime] = None
    is_expired: bool
    can_download: bool
    download_url: Optional[str] = None
    actor_id: Optional[int] = None
    actor_name: Optional[str] = None


class ReportHistoryListResponse(BaseModel):
    """Paginated export audit trail list response."""

    data: List[ReportHistoryItem]
    meta: PaginationMeta
