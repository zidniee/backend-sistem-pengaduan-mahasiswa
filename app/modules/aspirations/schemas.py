from datetime import date, datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.response import PaginationMeta


# ===========================================================================
# 1. Existing Active Metadata Schemas (Phase 2.1 — Unchanged Contract)
# ===========================================================================


class CategoryResponse(BaseModel):
    """Public metadata representation of an active aspiration category."""

    model_config = ConfigDict(from_attributes=True)

    id: int = Field(..., ge=1, description="ID stabil kategori dari tabel master kategori")
    nama: str = Field(..., description="Nama kanonik kategori aspirasi")
    deskripsi: Optional[str] = Field(
        default=None,
        description="Penjelasan cakupan kategori aspirasi",
    )
    target_sla_hari: int = Field(
        ...,
        ge=1,
        description="Target SLA penanganan default dalam satuan hari",
    )


class CategoryListResponse(BaseModel):
    """Direct domain payload for GET /api/v1/meta/categories."""

    categories: List[CategoryResponse] = Field(
        default_factory=list,
        description="Daftar kategori aspirasi aktif terurut berdasarkan ID",
    )


class TargetUnitResponse(BaseModel):
    """Canonical target unit metadata item for classification/routing reference."""

    nama: str = Field(..., description="Nama resmi biro/lembaga/unit tujuan UMS")


class TargetUnitListResponse(BaseModel):
    """Direct domain payload for GET /api/v1/meta/target-units."""

    target_units: List[TargetUnitResponse] = Field(
        default_factory=list,
        description="Daftar 13 unit tujuan kanonik sesuai model klasifikasi",
    )


# ===========================================================================
# 2. Public Aspiration Submission Schemas (Phase 2.2.0 Wave 4.2)
# ===========================================================================


def _strip_optional(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


class PublicAspirationCreateRequest(BaseModel):
    """Strict submission schema supporting 3 identity models (forbids manual kategori_id/is_publik/is_rahasia)."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    judul: str = Field(..., min_length=8, max_length=255, description="Judul singkat aspirasi (8-255 karakter)")
    isi: str = Field(..., min_length=25, max_length=10000, description="Uraian lengkap aspirasi (25-10000 karakter)")
    captcha_token: Optional[str] = Field(
        default=None,
        max_length=4096,
        description="Token CAPTCHA Cloudflare Turnstile (diverifikasi server-side)",
    )
    is_anonymous: bool = Field(
        default=False,
        description="False untuk non-anonim (default), True untuk mode anonim",
    )
    lokasi_id: Optional[int] = Field(
        default=None,
        ge=1,
        description="Opsi 1 lokasi: ID master lokasi_kejadian terdaftar (eksklusif dengan lokasi_lainnya)",
    )
    lokasi_lainnya: Optional[str] = Field(
        default=None,
        max_length=200,
        description="Opsi 2 lokasi: teks bebas lokasi kejadian 3-200 karakter (eksklusif dengan lokasi_id)",
    )
    tanggal_kejadian: Optional[date] = Field(
        default=None,
        description="Tanggal kejadian opsional (YYYY-MM-DD, tidak boleh tanggal masa depan)",
    )
    nama_pelapor: Optional[str] = Field(default=None, max_length=150)
    nim_pelapor: Optional[str] = Field(default=None, max_length=30)
    email_pelapor: Optional[str] = Field(default=None, max_length=150)
    whatsapp_pelapor: Optional[str] = Field(default=None, max_length=30)
    fakultas_id: Optional[int] = Field(default=None, ge=1)
    program_studi_id: Optional[int] = Field(default=None, ge=1)

    @field_validator("judul")
    @classmethod
    def validate_judul(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 8:
            raise ValueError("Judul aspirasi minimal 8 karakter.")
        return cleaned

    @field_validator("isi")
    @classmethod
    def validate_isi(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 25:
            raise ValueError("Isi aspirasi minimal 25 karakter.")
        return cleaned

    @field_validator(
        "captcha_token",
        "lokasi_lainnya",
        "nama_pelapor",
        "nim_pelapor",
        "email_pelapor",
        "whatsapp_pelapor",
    )
    @classmethod
    def normalize_optional_strings(cls, value: Optional[str]) -> Optional[str]:
        return _strip_optional(value)


class PublicAspirationCreateResponse(BaseModel):
    """Response for POST /api/v1/public/aspirations (kode_akses shown ONLY ONCE for non-login)."""

    id: int
    kode_pelacakan: str
    kode_akses: Optional[str] = None
    kode_akses_notice: Optional[str] = None
    status: str
    status_verifikasi: str
    is_anonymous: bool
    is_publik: bool
    ml_status: str
    lampiran_count: int
    created_at: datetime
    message: str = "Aspirasi berhasil dikirim."


# ===========================================================================
# 3. Two-Factor Public Tracking & Published Workflow Feed Schemas
# ===========================================================================


class PublicTrackRequest(BaseModel):
    """Two-factor non-login tracking request body (never passes access code in URL)."""

    model_config = ConfigDict(extra="forbid")

    kode_pelacakan: str = Field(..., min_length=4, max_length=30)
    kode_akses: str = Field(..., min_length=6, max_length=128)

    @field_validator("kode_pelacakan")
    @classmethod
    def clean_ticket(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if len(cleaned) < 4:
            raise ValueError("Nomor tiket pelacakan wajib diisi.")
        return cleaned

    @field_validator("kode_akses")
    @classmethod
    def clean_access_code(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 6:
            raise ValueError("Kode akses rahasia wajib diisi.")
        return cleaned


class PublicTimelineItemResponse(BaseModel):
    """Sanitized public status timeline item (strictly tampil_publik=True only)."""

    id: int
    status: str
    status_verifikasi: Optional[str] = None
    aksi_label: Optional[str] = None
    catatan_publik: str
    created_at: datetime


class PublicTrackItemResponse(BaseModel):
    """Sanitized aspiration progress view without any PII, access code, or internal metadata."""

    kode_pelacakan: str
    judul: str
    kategori: Optional[str] = None
    unit_tujuan: Optional[str] = None
    status: str
    status_verifikasi: str
    status_publik: str
    progress_percent: int
    is_publik: bool
    ringkasan_terakhir: Optional[str] = None
    created_at: datetime
    updated_at: datetime


class PublicTrackResponse(BaseModel):
    """Response payload for POST /api/v1/public/aspirations/track."""

    item: PublicTrackItemResponse
    public_timeline: List[PublicTimelineItemResponse] = Field(default_factory=list)
    survey_submitted: bool = False
    can_submit_survey: bool = False


class PublicFeedItemResponse(BaseModel):
    """Published aspiration item for GET /api/v1/public/aspirations (is_publik=True only, zero PII)."""

    kode_pelacakan: str
    judul: str
    kategori: Optional[str] = None
    unit_tujuan: Optional[str] = None
    status: str
    status_verifikasi: str
    status_publik: str
    progress_percent: int
    ringkasan_terakhir: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    public_timeline: List[PublicTimelineItemResponse] = Field(default_factory=list)


class PublicFeedListResponse(BaseModel):
    """Paginated published aspirations feed showing Commission I workflow tracking only."""

    data: List[PublicFeedItemResponse] = Field(default_factory=list)
    meta: PaginationMeta


# ===========================================================================
# 4. Authenticated Permanent Account History Schemas (/api/v1/my/aspirations)
# ===========================================================================


class MyAspirationSummaryResponse(BaseModel):
    """Permanent account history item owned by the authenticated reporter."""

    id: int
    kode_pelacakan: str
    judul: str
    kategori: Optional[str] = None
    unit_tujuan: Optional[str] = None
    status: str
    status_verifikasi: str
    status_publik: str
    progress_percent: int
    is_anonymous: bool
    is_publik: bool
    tanggal_kejadian: Optional[date] = None
    lampiran_count: int = 0
    created_at: datetime
    updated_at: datetime


class MyAspirationListResponse(BaseModel):
    """Paginated permanent history list for GET /api/v1/my/aspirations."""

    data: List[MyAspirationSummaryResponse] = Field(default_factory=list)
    meta: PaginationMeta


class MyAspirationDetailResponse(BaseModel):
    """Detailed view of a logged-in reporter's own aspiration (including own anonymous submission)."""

    id: int
    kode_pelacakan: str
    judul: str
    isi: str
    kategori: Optional[str] = None
    unit_tujuan: Optional[str] = None
    lokasi_id: Optional[int] = None
    lokasi_label: Optional[str] = None
    lokasi_lainnya: Optional[str] = None
    tanggal_kejadian: Optional[date] = None
    status: str
    status_verifikasi: str
    status_publik: str
    progress_percent: int
    is_anonymous: bool
    is_publik: bool
    ringkasan_terakhir: Optional[str] = None
    lampiran_count: int = 0
    public_timeline: List[PublicTimelineItemResponse] = Field(default_factory=list)
    survey_submitted: bool = False
    can_submit_survey: bool = False
    created_at: datetime
    updated_at: datetime


# ===========================================================================
# 5. Public Satisfaction Survey & Aggregate Transparency Statistics (Stage 7.3)
# ===========================================================================


class PublicSurveyCreateRequest(BaseModel):
    """Post-resolution satisfaction survey submission verified via owner session OR 2FA ticket+code."""

    model_config = ConfigDict(extra="forbid")

    skor_bintang: int = Field(
        ...,
        ge=1,
        le=5,
        description="Skor kepuasan bintang antara 1 sampai 5",
    )
    ulasan: Optional[str] = Field(
        default=None,
        max_length=2000,
        description="Ulasan atau komentar opsional pasca-penyelesaian (maks. 2000 karakter)",
    )
    kode_akses: Optional[str] = Field(
        default=None,
        min_length=6,
        max_length=128,
        description="Kode akses rahasia (wajib untuk pelapor tanpa login atau verifikasi 2FA)",
    )

    @field_validator("ulasan", mode="before")
    @classmethod
    def clean_ulasan(cls, value: Optional[str]) -> Optional[str]:
        if isinstance(value, str):
            return _strip_optional(value)
        return value

    @field_validator("kode_akses", mode="before")
    @classmethod
    def clean_access_code(cls, value: Optional[str]) -> Optional[str]:
        if isinstance(value, str):
            cleaned = value.strip()
            return cleaned or None
        return value


class PublicSurveyResponse(BaseModel):
    """Sanitized confirmation payload after a satisfaction survey is recorded."""

    id: int
    kode_pelacakan: str
    skor_bintang: int
    survey_submitted: bool = True
    created_at: datetime
    message: str = "Terima kasih, survei kepuasan Anda berhasil disimpan."


class PublicStatisticsSummary(BaseModel):
    """Aggregate public transparency KPIs (strictly zero PII & zero internal notes)."""

    total_aspirasi: int = 0
    menunggu_verifikasi: int = 0
    sedang_diproses: int = 0
    selesai: int = 0
    ditolak: int = 0
    tingkat_penyelesaian_persen: float = 0.0
    rata_rata_penyelesaian_hari: Optional[float] = None
    survei_total_responden: int = 0
    survei_rata_rata_bintang: Optional[float] = None
    survei_status: str = "Belum Tersedia"


class PublicCategoryStatItem(BaseModel):
    """Aggregate public aspiration count by category."""

    kategori_id: Optional[int] = None
    kategori_nama: str
    total: int
    selesai: int
    persentase: float


class PublicStatusStatItem(BaseModel):
    """Aggregate public aspiration count by public-mapped status."""

    status_publik: str
    total: int
    persentase: float


class PublicLocationStatItem(BaseModel):
    """Aggregate public aspiration count grouped strictly by registered building or generic bucket."""

    lokasi_label: str
    total: int
    persentase: float


class PublicMonthlyTrendItem(BaseModel):
    """Aggregate monthly UTC inflow and completion count."""

    bulan: str
    label: str
    total_masuk: int
    total_selesai: int


class PublicStatisticsResponse(BaseModel):
    """Response payload for GET /api/v1/public/aspirations/statistics."""

    period: str
    summary: PublicStatisticsSummary
    by_category: List[PublicCategoryStatItem] = Field(default_factory=list)
    by_status: List[PublicStatusStatItem] = Field(default_factory=list)
    by_location: List[PublicLocationStatItem] = Field(default_factory=list)
    monthly_trends: List[PublicMonthlyTrendItem] = Field(default_factory=list)
