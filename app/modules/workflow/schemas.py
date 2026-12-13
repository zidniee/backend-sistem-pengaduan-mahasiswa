from datetime import date, datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.response import PaginationMeta
from app.modules.aspirations.models import StatusAspirasi, StatusVerifikasi, UrgensiAspirasi
from app.modules.classification.api.schemas import (
    ClassificationValidationHistoryItem,
    MlPredictionItem,
)
from app.modules.workflow.transitions import VerificationAction


def _clean_optional_text(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


# ===========================================================================
# 1. Shared Nested DTOs (Privacy-Safe, Zero Secret/Hash Leakage)
# ===========================================================================


class StaffActorSummary(BaseModel):
    """Minimal staff identity displayed in workflow timelines and PIC assignments."""

    id: int
    nama: str
    role: str


class AttachmentMetadataSummary(BaseModel):
    """Safe attachment metadata (never exposes server filesystem storage_key)."""

    id: int
    nama_file: str
    mime_type: str
    ukuran_kb: int
    tipe_lampiran: str
    created_at: datetime


class InternalReporterListSummary(BaseModel):
    """Privacy-safe reporter summary for intake/case listings (zero PII/contact on anonymous)."""

    is_anonymous: bool
    label_pelapor: str
    nama_pelapor: Optional[str] = None
    nim_pelapor: Optional[str] = None


class RestrictedContactDetail(BaseModel):
    """Restricted follow-up contact block enforced by AspirationPrivacyPolicy (D-03/D-04).

    On anonymous rows, `nama_pelapor` and `nim_pelapor` are ALWAYS None; only voluntary
    follow-up contact (`email_pelapor`, `whatsapp_pelapor`) is returned to authorized actors.
    """

    is_anonymous: bool
    nama_pelapor: Optional[str] = None
    nim_pelapor: Optional[str] = None
    email_pelapor: Optional[str] = None
    whatsapp_pelapor: Optional[str] = None


class WorkflowStatusHistoryItem(BaseModel):
    """Immutable append-only status & follow-up history entry from `riwayat_status`."""

    id: int
    status: str
    status_verifikasi: Optional[str] = None
    aksi_label: Optional[str] = None
    catatan_publik: str
    tampil_publik: bool
    aktor: Optional[StaffActorSummary] = None
    created_at: datetime


class WorkflowAssignmentHistoryItem(BaseModel):
    """Immutable append-only PIC assignment audit entry from `riwayat_penugasan`."""

    id: int
    pic_sebelumnya: Optional[StaffActorSummary] = None
    pic_baru: StaffActorSummary
    ditugaskan_oleh: Optional[StaffActorSummary] = None
    tenggat_tugas: Optional[date] = None
    catatan: Optional[str] = None
    created_at: datetime


# ===========================================================================
# 2. Request Schemas (Strict `extra="forbid"`)
# ===========================================================================


class DashboardManualAspirationCreateRequest(BaseModel):
    """Payload for POST /api/v1/dashboard/aspirations (manual intake entry by coordinator)."""

    model_config = ConfigDict(extra="forbid")

    judul: str = Field(..., min_length=8, max_length=255)
    isi: str = Field(..., min_length=25, max_length=10000)
    is_anonymous: bool = Field(default=False)
    lokasi_id: Optional[int] = Field(default=None, ge=1)
    lokasi_lainnya: Optional[str] = Field(default=None, max_length=200)
    tanggal_kejadian: Optional[date] = Field(default=None)
    nama_pelapor: Optional[str] = Field(default=None, max_length=150)
    nim_pelapor: Optional[str] = Field(default=None, max_length=30)
    email_pelapor: Optional[str] = Field(default=None, max_length=150)
    whatsapp_pelapor: Optional[str] = Field(default=None, max_length=30)
    fakultas_id: Optional[int] = Field(default=None, ge=1)
    program_studi_id: Optional[int] = Field(default=None, ge=1)
    kategori_id: Optional[int] = Field(default=None, ge=1)
    urgensi: UrgensiAspirasi = Field(default=UrgensiAspirasi.SEDANG)
    unit_tujuan: Optional[str] = Field(default=None, max_length=150)
    status_verifikasi: StatusVerifikasi = Field(default=StatusVerifikasi.MENUNGGU_VERIFIKASI)
    is_publik: bool = Field(default=False)
    alasan_pembatasan_publik: Optional[str] = Field(default=None, max_length=255)
    catatan: Optional[str] = Field(default=None, max_length=2000)
    tampil_publik: bool = Field(default=True)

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
        "lokasi_lainnya",
        "nama_pelapor",
        "nim_pelapor",
        "email_pelapor",
        "whatsapp_pelapor",
        "unit_tujuan",
        "alasan_pembatasan_publik",
        "catatan",
    )
    @classmethod
    def normalize_optional_strings(cls, value: Optional[str]) -> Optional[str]:
        return _clean_optional_text(value)

    @model_validator(mode="after")
    def validate_manual_initial_status(self) -> "DashboardManualAspirationCreateRequest":
        if self.status_verifikasi not in {
            StatusVerifikasi.MENUNGGU_VERIFIKASI,
            StatusVerifikasi.DITERIMA,
        }:
            raise ValueError(
                "Status verifikasi awal pencatatan manual hanya boleh menunggu_verifikasi atau diterima."
            )
        return self


class AspirationVerifyUpdateRequest(BaseModel):
    """Payload for PATCH /api/v1/dashboard/aspirations/{aspiration_id}.

    Supports Commission I intake verification (`accept`, `request_info`,
    `reopen_verification`, `reject`) and/or publication visibility curation (`is_publik`).
    """

    model_config = ConfigDict(extra="forbid")

    action: Optional[VerificationAction] = Field(
        default=None,
        description="Aksi verifikasi: accept, request_info, reopen_verification, atau reject",
    )
    catatan: Optional[str] = Field(
        default=None,
        max_length=2000,
        description="Catatan verifikasi/klarifikasi untuk riwayat status",
    )
    alasan_penolakan: Optional[str] = Field(
        default=None,
        max_length=2000,
        description="Wajib >= 10 karakter saat action='reject'",
    )
    is_publik: Optional[bool] = Field(
        default=None,
        description="Kendali publikasi pada halaman progres publik (default false)",
    )
    alasan_pembatasan_publik: Optional[str] = Field(
        default=None,
        max_length=255,
        description="Alasan opsional pembatasan publikasi bila is_publik=false",
    )
    kategori_id: Optional[int] = Field(
        default=None,
        ge=1,
        description="Penetapan kategori manual opsional dari master kategori aktif",
    )
    urgensi: Optional[UrgensiAspirasi] = Field(
        default=None,
        description="Penetapan urgensi opsional oleh Ketua Komisi I",
    )
    unit_tujuan: Optional[str] = Field(
        default=None,
        max_length=150,
        description="Penetapan unit tujuan opsional dari daftar 13 unit tujuan resmi",
    )
    tampil_publik: bool = Field(
        default=True,
        description="Apakah entri riwayat status verifikasi tampil pada linimasa pelapor/publik",
    )

    @field_validator("catatan", "alasan_penolakan", "alasan_pembatasan_publik", "unit_tujuan")
    @classmethod
    def strip_optional_fields(cls, value: Optional[str]) -> Optional[str]:
        return _clean_optional_text(value)

    @model_validator(mode="after")
    def validate_action_requirements(self) -> "AspirationVerifyUpdateRequest":
        meaningful_fields = self.model_fields_set - {"tampil_publik"}
        if not meaningful_fields:
            raise ValueError(
                "Minimal satu aksi verifikasi atau pembaruan kurasi harus dikirim."
            )
        if self.action == VerificationAction.REQUEST_INFO:
            if not self.catatan or len(self.catatan) < 5:
                raise ValueError(
                    "Catatan klarifikasi (minimal 5 karakter) wajib diisi untuk aksi request_info."
                )
        if self.action == VerificationAction.REJECT:
            if not self.alasan_penolakan or len(self.alasan_penolakan) < 10:
                raise ValueError(
                    "Alasan penolakan minimal 10 karakter wajib diisi untuk aksi reject."
                )
            if self.is_publik is True:
                raise ValueError("Aspirasi yang ditolak tidak dapat dipublikasikan (is_publik=true).")
        return self


class PromoteAspirationRequest(BaseModel):
    """Payload for POST /api/v1/dashboard/aspirations/{aspiration_id}/promote."""

    model_config = ConfigDict(extra="forbid")

    kategori_id: Optional[int] = Field(default=None, ge=1)
    urgensi: Optional[UrgensiAspirasi] = Field(default=None)
    unit_tujuan: Optional[str] = Field(default=None, max_length=150)
    tenggat_sla_hari: Optional[int] = Field(
        default=None,
        ge=1,
        le=365,
        description="Override target SLA dalam hari (default mengikuti target_sla_hari kategori atau 7 hari)",
    )
    penanggung_jawab_id: Optional[int] = Field(
        default=None,
        ge=1,
        description="Opsional ID pengurus Komisi I sebagai PIC awal kasus",
    )
    tenggat_tugas: Optional[date] = Field(
        default=None,
        description="Opsional tenggat tugas PIC awal (YYYY-MM-DD)",
    )
    catatan_penugasan: Optional[str] = Field(
        default=None,
        max_length=1000,
        description="Opsional catatan instruksi penugasan PIC awal",
    )
    catatan: Optional[str] = Field(
        default=None,
        max_length=2000,
        description="Opsional catatan publik promosi kasus pada riwayat status",
    )
    is_publik: Optional[bool] = Field(default=None)
    alasan_pembatasan_publik: Optional[str] = Field(default=None, max_length=255)
    tampil_publik: bool = Field(default=True)

    @field_validator("catatan", "catatan_penugasan", "alasan_pembatasan_publik", "unit_tujuan")
    @classmethod
    def strip_optional_fields(cls, value: Optional[str]) -> Optional[str]:
        return _clean_optional_text(value)


class AssignCasePicRequest(BaseModel):
    """Payload for POST /api/v1/dashboard/cases/{case_id}/assign."""

    model_config = ConfigDict(extra="forbid")

    penanggung_jawab_id: int = Field(
        ...,
        ge=1,
        description="ID pengguna pengurus Komisi I (anggota/koordinator aktif) sebagai PIC kasus",
    )
    tenggat_tugas: Optional[date] = Field(
        default=None,
        description="Opsional tenggat tugas PIC (YYYY-MM-DD)",
    )
    catatan: Optional[str] = Field(
        default=None,
        max_length=1000,
        description="Catatan penugasan atau alasan pengalihan PIC",
    )
    tampil_publik: bool = Field(
        default=False,
        description="Default false agar catatan penugasan internal tidak tampil ke publik",
    )

    @field_validator("catatan")
    @classmethod
    def strip_catatan(cls, value: Optional[str]) -> Optional[str]:
        return _clean_optional_text(value)


class UpdateCaseRequest(BaseModel):
    """Payload for PATCH /api/v1/dashboard/cases/{case_id}.

    Enforces least-privilege separation in service:
    - `aspiration.update` + PIC ownership: progress transitions (`Ditindaklanjuti` <-> `Menunggu Tanggapan`)
      and follow-up notes (`catatan`).
    - `aspiration.resolve` (Ketua Komisi I): closing (`Selesai`), re-opening (`Selesai -> Ditindaklanjuti`),
      priority (`urgensi`), escalation (`dieskalasi`, `tujuan_eskalasi`), `kategori_id`, `is_publik`.
    """

    model_config = ConfigDict(extra="forbid")

    status: Optional[StatusAspirasi] = Field(
        default=None,
        description="Status target kasus (Ditindaklanjuti, Menunggu Tanggapan, atau Selesai)",
    )
    catatan: Optional[str] = Field(
        default=None,
        max_length=4000,
        description="Catatan progres tindak lanjut atau alasan pembukaan kembali kasus",
    )
    aksi_label: Optional[str] = Field(
        default=None,
        max_length=100,
        description="Label ringkas aktivitas tindak lanjut pada riwayat status",
    )
    tampil_publik: bool = Field(
        default=True,
        description="Apakah catatan tindak lanjut tampil pada linimasa publik/pelapor",
    )
    hasil_akhir: Optional[str] = Field(
        default=None,
        max_length=4000,
        description="Wajib >= 10 karakter saat menutup kasus ke status Selesai",
    )
    urgensi: Optional[UrgensiAspirasi] = Field(default=None)
    dieskalasi: Optional[bool] = Field(default=None)
    tujuan_eskalasi: Optional[str] = Field(default=None, max_length=150)
    kategori_id: Optional[int] = Field(default=None, ge=1)
    unit_tujuan: Optional[str] = Field(default=None, max_length=150)
    is_publik: Optional[bool] = Field(default=None)
    alasan_pembatasan_publik: Optional[str] = Field(default=None, max_length=255)

    @field_validator(
        "catatan",
        "aksi_label",
        "hasil_akhir",
        "tujuan_eskalasi",
        "unit_tujuan",
        "alasan_pembatasan_publik",
    )
    @classmethod
    def strip_optional_fields(cls, value: Optional[str]) -> Optional[str]:
        return _clean_optional_text(value)

    @model_validator(mode="after")
    def validate_payload(self) -> "UpdateCaseRequest":
        meaningful_fields = self.model_fields_set - {"tampil_publik", "aksi_label"}
        if not meaningful_fields:
            raise ValueError(
                "Minimal satu field pembaruan kasus atau catatan tindak lanjut harus dikirim."
            )
        if self.status == StatusAspirasi.SELESAI:
            if not self.hasil_akhir or len(self.hasil_akhir) < 10:
                raise ValueError(
                    "hasil_akhir minimal 10 karakter wajib diisi saat menutup kasus menjadi Selesai."
                )
        if self.dieskalasi is True and not self.tujuan_eskalasi:
            raise ValueError(
                "tujuan_eskalasi wajib diisi saat menandai kasus sebagai dieskalasi."
            )
        return self


# ===========================================================================
# 3. Response Schemas (Direct Domain `snake_case` Payloads)
# ===========================================================================


class DashboardAspirationListItem(BaseModel):
    """Sanitized aspiration/case summary row for Commission I listings."""

    id: int
    kode_pelacakan: str
    nomor_kasus: Optional[str] = None
    judul: str
    kategori_id: Optional[int] = None
    kategori_nama: Optional[str] = None
    unit_tujuan_id: Optional[int] = None
    unit_tujuan: Optional[str] = None
    status_verifikasi: str
    status: str
    status_publik: str
    progress_percent: int
    urgensi: str
    is_publik: bool
    dieskalasi: bool
    pelapor: InternalReporterListSummary
    penanggung_jawab: Optional[StaffActorSummary] = None
    tenggat_sla: Optional[datetime] = None
    selesai_pada: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime


class DashboardAspirationListResponse(BaseModel):
    """Paginated listing response for GET /api/v1/dashboard/aspirations and /cases."""

    data: List[DashboardAspirationListItem]
    meta: PaginationMeta


class DashboardAspirationDetailItem(BaseModel):
    """Detailed Commission I aspiration/case view with strict privacy projection."""

    id: int
    kode_pelacakan: str
    nomor_kasus: Optional[str] = None
    judul: str
    isi: str
    mode_identitas: str
    is_anonymous: bool
    is_publik: bool
    alasan_pembatasan_publik: Optional[str] = None
    kategori_id: Optional[int] = None
    kategori_nama: Optional[str] = None
    unit_tujuan_id: Optional[int] = None
    unit_tujuan: Optional[str] = None
    fakultas_id: Optional[int] = None
    fakultas_nama: Optional[str] = None
    program_studi_id: Optional[int] = None
    program_studi_nama: Optional[str] = None
    lokasi_id: Optional[int] = None
    lokasi_ringkas: Optional[str] = None
    lokasi_lainnya: Optional[str] = None
    tanggal_kejadian: Optional[date] = None
    status_verifikasi: str
    status: str
    status_publik: str
    progress_percent: int
    urgensi: str
    catatan_verifikasi: Optional[str] = None
    alasan_penolakan: Optional[str] = None
    diverifikasi_oleh: Optional[StaffActorSummary] = None
    diverifikasi_pada: Optional[datetime] = None
    dipromosikan_oleh: Optional[StaffActorSummary] = None
    dipromosikan_pada: Optional[datetime] = None
    penanggung_jawab: Optional[StaffActorSummary] = None
    direspons_pertama_pada: Optional[datetime] = None
    tenggat_sla: Optional[datetime] = None
    selesai_pada: Optional[datetime] = None
    dieskalasi: bool
    tujuan_eskalasi: Optional[str] = None
    catatan_terakhir: Optional[str] = None
    hasil_akhir: Optional[str] = None
    kontak_tindak_lanjut: RestrictedContactDetail
    lampiran: List[AttachmentMetadataSummary]
    created_at: datetime
    updated_at: datetime


class DashboardAspirationDetailResponse(BaseModel):
    """Response for GET /api/v1/dashboard/aspirations/{id} and /cases/{id}."""

    item: DashboardAspirationDetailItem
    riwayat_status: List[WorkflowStatusHistoryItem]
    riwayat_penugasan: List[WorkflowAssignmentHistoryItem]
    prediksi_ml_terbaru: Optional[MlPredictionItem] = None
    riwayat_prediksi_ml: List[MlPredictionItem] = Field(default_factory=list)
    riwayat_validasi_klasifikasi: List[ClassificationValidationHistoryItem] = Field(
        default_factory=list
    )


class DashboardAspirationMutationResponse(BaseModel):
    """Response for manual entry, verification, promotion, and case update mutations."""

    item: DashboardAspirationDetailItem
    riwayat_status: List[WorkflowStatusHistoryItem]
    riwayat_penugasan: List[WorkflowAssignmentHistoryItem]
    prediksi_ml_terbaru: Optional[MlPredictionItem] = None
    ml_status: Optional[str] = None
    message: str


class PicWorkloadWarning(BaseModel):
    """Non-blocking operational workload advisory for PIC assignment."""

    ketersediaan: Optional[str] = None
    kasus_aktif: int
    kapasitas_maksimal: Optional[int] = None
    peringatan: Optional[str] = None


class AssignCasePicResponse(BaseModel):
    """Response for POST /api/v1/dashboard/cases/{case_id}/assign."""

    item: DashboardAspirationDetailItem
    assignment: WorkflowAssignmentHistoryItem
    workload_advisory: PicWorkloadWarning
    message: str


class CaseTimelineEventItem(BaseModel):
    """Unified chronological audit timeline item merging status & PIC assignment events."""

    event_id: str
    jenis_aktivitas: str
    aksi_label: str
    aktor: Optional[StaffActorSummary] = None
    waktu: datetime
    status_sebelum: Optional[str] = None
    status_sesudah: Optional[str] = None
    pic_sebelumnya: Optional[StaffActorSummary] = None
    pic_baru: Optional[StaffActorSummary] = None
    catatan: Optional[str] = None
    tampil_publik: bool


class CaseHistoryResponse(BaseModel):
    """Response for GET /api/v1/dashboard/cases/{case_id}/history."""

    aspiration_id: int
    kode_pelacakan: str
    nomor_kasus: str
    riwayat_status: List[WorkflowStatusHistoryItem]
    riwayat_penugasan: List[WorkflowAssignmentHistoryItem]
    timeline: List[CaseTimelineEventItem] = Field(default_factory=list)
