"""Pydantic v2 request and response schemas for Advocacy Management (Audiensi, Bank Isu & Agenda Parlemen)."""

from datetime import date, datetime, time
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from app.core.response import PaginationMeta
from app.modules.advocacy.models import (
    StatusAgendaParlemen,
    StatusAudiensi,
    StatusRekomendasiIsu,
)
from app.modules.aspirations.models import UrgensiAspirasi


class AudienceLeaderSummary(BaseModel):
    """Minimal staff identity for the presiding audience leader."""

    id: int
    nama: str
    role: str


class LinkedAspirationSummary(BaseModel):
    """Privacy-safe aspiration summary linked via `audiensi_aspirasi` (zero reporter PII)."""

    id: int
    kode_pelacakan: str
    nomor_kasus: Optional[str] = None
    judul: str
    status: str
    urgensi: str


class AudienceItem(BaseModel):
    """Standard Commission I campus audience payload."""

    id: int
    judul: str
    tanggal: date
    waktu_label: Optional[str] = None
    lokasi: Optional[str] = None
    unit_tujuan: str
    pimpinan: Optional[AudienceLeaderSummary] = None
    status: str
    ringkasan: Optional[str] = None
    hasil: Optional[str] = None
    linked_aspirations: List[LinkedAspirationSummary] = Field(default_factory=list)
    linked_aspirations_count: int = 0
    created_at: datetime
    updated_at: datetime


class AudienceCreateRequest(BaseModel):
    """Payload to record a new Commission I campus audience meeting."""

    judul: str = Field(..., min_length=3, max_length=255)
    tanggal: date
    waktu_label: Optional[str] = Field(None, max_length=50)
    waktu_mulai: Optional[time] = None
    waktu_selesai: Optional[time] = None
    lokasi: Optional[str] = Field(None, max_length=150)
    unit_tujuan: str = Field(..., min_length=1, max_length=150)
    pimpinan_id: Optional[int] = Field(None, ge=1)
    status: StatusAudiensi = StatusAudiensi.TERJADWAL
    ringkasan: Optional[str] = None
    hasil: Optional[str] = None
    aspirasi_ids: List[int] = Field(default_factory=list)
    related_ticket_codes: List[str] = Field(default_factory=list)


class AudienceUpdateRequest(BaseModel):
    """Partial update payload for an existing Commission I audience meeting."""

    judul: Optional[str] = Field(None, min_length=3, max_length=255)
    tanggal: Optional[date] = None
    waktu_label: Optional[str] = Field(None, max_length=50)
    waktu_mulai: Optional[time] = None
    waktu_selesai: Optional[time] = None
    lokasi: Optional[str] = Field(None, max_length=150)
    unit_tujuan: Optional[str] = Field(None, min_length=1, max_length=150)
    pimpinan_id: Optional[int] = Field(None, ge=1)
    status: Optional[StatusAudiensi] = None
    ringkasan: Optional[str] = None
    hasil: Optional[str] = None
    aspirasi_ids: Optional[List[int]] = None
    related_ticket_codes: Optional[List[str]] = None


class AudienceListResponse(BaseModel):
    """Paginated list of campus audience meetings."""

    data: List[AudienceItem]
    meta: PaginationMeta


class AudienceMutationResponse(BaseModel):
    """Standard mutation envelope for audience creation, update, and soft delete."""

    message: str
    audience: AudienceItem


# ===========================================================================
# Stage 3: Bank Isu / Rekomendasi Isu & Pemetaan Isu (Bebas PII)
# ===========================================================================


class IssueCategorySummary(BaseModel):
    """Minimal active category reference attached to an issue recommendation."""

    id: int
    nama: str


class IssueAuthorSummary(BaseModel):
    """Minimal staff identity for the recommendation creator."""

    id: int
    nama: str
    role: str


class IssueItem(BaseModel):
    """Standard strategic issue recommendation payload from `rekomendasi_isu`."""

    id: int
    kode: str
    judul: str
    kategori: IssueCategorySummary
    cakupan_kampus: str
    unit_tujuan: str
    urgensi: str
    status: str
    isi_rekomendasi: str
    dibuat_oleh: Optional[IssueAuthorSummary] = None
    created_at: datetime
    updated_at: datetime


class IssueCreateRequest(BaseModel):
    """Payload to create a strategic issue recommendation in Bank Isu."""

    kode: Optional[str] = Field(None, min_length=3, max_length=30)
    judul: str = Field(..., min_length=3, max_length=255)
    kategori_id: int = Field(..., ge=1)
    cakupan_kampus: str = Field(..., min_length=2, max_length=150)
    unit_tujuan: str = Field(..., min_length=1, max_length=150)
    urgensi: UrgensiAspirasi = UrgensiAspirasi.SEDANG
    status: StatusRekomendasiIsu = StatusRekomendasiIsu.KAJIAN
    isi_rekomendasi: str = Field(..., min_length=10)


class IssueUpdateRequest(BaseModel):
    """Partial update payload for an existing strategic issue recommendation."""

    kode: Optional[str] = Field(None, min_length=3, max_length=30)
    judul: Optional[str] = Field(None, min_length=3, max_length=255)
    kategori_id: Optional[int] = Field(None, ge=1)
    cakupan_kampus: Optional[str] = Field(None, min_length=2, max_length=150)
    unit_tujuan: Optional[str] = Field(None, min_length=1, max_length=150)
    urgensi: Optional[UrgensiAspirasi] = None
    status: Optional[StatusRekomendasiIsu] = None
    isi_rekomendasi: Optional[str] = Field(None, min_length=10)


class IssueMappingSummary(BaseModel):
    """Aggregated issue mapping KPIs & recommendation counts by status (zero PII)."""

    total_isu: int = 0
    tinggi_kritis: int = 0
    total_rekomendasi: int = 0
    dominant_category_name: Optional[str] = None
    dominant_category_count: int = 0
    dominant_unit_name: Optional[str] = None
    dominant_unit_count: int = 0
    recommendations_by_status: Dict[str, int] = Field(default_factory=dict)


class IssueClusterRecommendationRef(BaseModel):
    """Recommendation summary linked to an issue domain cluster."""

    id: int
    kode: str
    judul: str
    cakupan_kampus: str
    status: str


class IssueClusterItem(BaseModel):
    """Privacy-safe aggregated aspiration issue cluster grouped by (kategori, unit_tujuan, urgensi)."""

    kategori_id: Optional[int] = None
    kategori_nama: str
    unit_tujuan: str
    urgensi: str
    jumlah_aspirasi: int = 0
    rekomendasi_terkait: List[IssueClusterRecommendationRef] = Field(default_factory=list)


class IssueMappingResponse(BaseModel):
    """Full PII-free Issue Mapping analytics reusing `ReportsService` & `ReportsRepository`."""

    generated_at: datetime
    privacy_mode: str = "standar-kelembagaan"
    filters_applied: Dict[str, Any] = Field(default_factory=dict)
    summary: IssueMappingSummary
    distributions: Dict[str, Any] = Field(default_factory=dict)
    clusters: List[IssueClusterItem] = Field(default_factory=list)


class IssueListResponse(BaseModel):
    """Paginated list of issue recommendations with optional aggregated mapping summary."""

    data: List[IssueItem]
    meta: PaginationMeta
    mapping_summary: Optional[IssueMappingSummary] = None


class IssueMutationResponse(BaseModel):
    """Standard mutation envelope for issue recommendation creation, update, and soft delete."""

    message: str
    issue: IssueItem


# ===========================================================================
# Stage 4: Agenda Parlemen (`agenda_parlemen`)
# ===========================================================================


class AgendaItem(BaseModel):
    """Standard Commission I / DPM parliament agenda payload."""

    id: int
    judul: str
    jenis: str
    tanggal: date
    waktu_label: Optional[str] = None
    lokasi: Optional[str] = None
    penyelenggara: Optional[str] = None
    status: str
    created_at: datetime
    updated_at: datetime


class AgendaCreateRequest(BaseModel):
    """Payload to schedule a new DPM parliament agenda."""

    judul: str = Field(..., min_length=3, max_length=255)
    jenis: str = Field(..., min_length=2, max_length=80)
    tanggal: date
    waktu_label: Optional[str] = Field(None, max_length=50)
    waktu_mulai: Optional[time] = None
    waktu_selesai: Optional[time] = None
    lokasi: Optional[str] = Field(None, max_length=150)
    penyelenggara: Optional[str] = Field(None, max_length=150)
    status: StatusAgendaParlemen = StatusAgendaParlemen.TERJADWAL


class AgendaUpdateRequest(BaseModel):
    """Partial update payload for an existing parliament agenda."""

    judul: Optional[str] = Field(None, min_length=3, max_length=255)
    jenis: Optional[str] = Field(None, min_length=2, max_length=80)
    tanggal: Optional[date] = None
    waktu_label: Optional[str] = Field(None, max_length=50)
    waktu_mulai: Optional[time] = None
    waktu_selesai: Optional[time] = None
    lokasi: Optional[str] = Field(None, max_length=150)
    penyelenggara: Optional[str] = Field(None, max_length=150)
    status: Optional[StatusAgendaParlemen] = None


class AgendaListResponse(BaseModel):
    """Paginated list of parliament agendas."""

    data: List[AgendaItem]
    meta: PaginationMeta


class AgendaMutationResponse(BaseModel):
    """Standard mutation envelope for parliament agenda creation, update, and soft delete."""

    message: str
    agenda: AgendaItem
