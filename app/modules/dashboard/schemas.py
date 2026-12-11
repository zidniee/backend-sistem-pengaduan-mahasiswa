"""Pydantic schemas for Commission I Dashboard Summary & Team analytics endpoints."""

from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, Field


class DashboardFilterContext(BaseModel):
    """Echoed normalized query filters applied to dashboard aggregations."""

    period: str
    date_from: Optional[str] = None
    date_to: Optional[str] = None
    kategori_id: Optional[int] = None
    urgensi: Optional[str] = None
    unit_tujuan: Optional[str] = None
    status: Optional[str] = None


class AspirationSummaryCounts(BaseModel):
    """Breakdown of intake aspirations without conflating non-cases and promoted cases."""

    total_aspirasi: int
    aspirasi_masuk_periode: int
    aspirasi_menunggu_verifikasi: int
    aspirasi_butuh_info: int
    aspirasi_dalam_verifikasi: int
    aspirasi_diterima_non_kasus: int
    aspirasi_diterima_total: int
    aspirasi_ditolak: int


class CaseSummaryCounts(BaseModel):
    """Breakdown of promoted operational cases (`diteruskan_kasus` with unique `nomor_kasus`)."""

    total_kasus: int
    kasus_aktif: int
    kasus_ditinjau: int
    kasus_ditindaklanjuti: int
    kasus_menunggu_tanggapan: int
    kasus_selesai: int
    kasus_terlambat: int
    kasus_terlambat_aktif: int


class DashboardKpiMetrics(BaseModel):
    """Operational SLA and performance KPIs matching `docs/PRD.md` §6.8."""

    fast_response_hours: Optional[float] = None
    resolution_rate_percent: float
    avg_resolution_days: Optional[float] = None
    escalation_rate_percent: float
    escalated_cases_count: int


class StudentSatisfactionSummary(BaseModel):
    """Survey rating aggregate; never fabricates scores when no respondents exist."""

    available: bool
    avg_score: Optional[float] = None
    respondent_count: int


class StatusPipelineStageItem(BaseModel):
    """Stage bucket in the Commission I 5-stage workflow pipeline."""

    stage_key: str
    label: str
    jumlah: int


class CategoryDistributionItem(BaseModel):
    """Category breakdown across aspirations and promoted cases."""

    kategori_id: Optional[int] = None
    kategori_nama: str
    jumlah_aspirasi: int
    jumlah_kasus: int


class UrgencyDistributionItem(BaseModel):
    """Urgency distribution across aspirations and promoted cases."""

    urgensi: str
    jumlah_aspirasi: int
    jumlah_kasus: int


class TargetUnitDistributionItem(BaseModel):
    """Target unit distribution across aspirations and promoted cases."""

    unit_tujuan: str
    jumlah_aspirasi: int
    jumlah_kasus: int


class MonthlyTrendPoint(BaseModel):
    """Monthly volume point grouping intake creations (`created_at`) vs closures (`selesai_pada`)."""

    bulan: str = Field(..., description="Format YYYY-MM (UTC)")
    aspirasi_masuk: int
    kasus_selesai: int


class MlSummaryCounts(BaseModel):
    """Aggregated Linear SVM + TF-IDF inference and HITL validation counts."""

    total_prediksi: int
    berhasil: int
    gagal: int
    pending_validasi: int
    approved: int
    corrected: int


class AttentionCaseItem(BaseModel):
    """Privacy-safe attention case summary (top overdue/critical/escalated active cases; zero reporter PII)."""

    id: int
    kode_pelacakan: str
    nomor_kasus: str
    judul: str
    kategori_nama: Optional[str] = None
    unit_tujuan: Optional[str] = None
    urgensi: str
    status: str
    dieskalasi: bool
    is_overdue: bool
    tenggat_sla: Optional[datetime] = None
    penanggung_jawab_nama: Optional[str] = None
    created_at: datetime


class DashboardRecentActivityItem(BaseModel):
    """Privacy-safe recent workflow/handling activity item (zero reporter PII)."""

    id: int
    aspirasi_id: int
    kode_pelacakan: str
    nomor_kasus: Optional[str] = None
    status: str
    status_verifikasi: Optional[str] = None
    aksi_label: str
    aktor_nama: Optional[str] = None
    aktor_role: Optional[str] = None
    tampil_publik: bool
    created_at: datetime


class UpcomingAgendaItem(BaseModel):
    """Scheduled or ongoing parliament agenda item from `agenda_parlemen`."""

    id: int
    judul: str
    jenis: str
    tanggal: str
    waktu_label: Optional[str] = None
    lokasi: Optional[str] = None
    penyelenggara: Optional[str] = None
    status: str


class DashboardSummaryResponse(BaseModel):
    """Consolidated summary payload for `GET /api/v1/dashboard/summary`."""

    period_key: str
    range_months: int
    filters: DashboardFilterContext
    ringkasan_aspirasi: AspirationSummaryCounts
    ringkasan_kasus: CaseSummaryCounts
    kpi: DashboardKpiMetrics
    kepuasan_mahasiswa: StudentSatisfactionSummary
    alur_status: List[StatusPipelineStageItem]
    distribusi_kategori: List[CategoryDistributionItem]
    distribusi_urgensi: List[UrgencyDistributionItem]
    distribusi_unit_tujuan: List[TargetUnitDistributionItem]
    tren_bulanan: List[MonthlyTrendPoint]
    rekap_ml: MlSummaryCounts
    top_kasus_perhatian: List[AttentionCaseItem]
    aktivitas_terbaru: List[DashboardRecentActivityItem]
    agenda_mendatang: List[UpcomingAgendaItem]
    generated_at: datetime


class TeamMemberWorkloadItem(BaseModel):
    """Non-ranked operational workload and case handling summary for one Commission I member."""

    pengguna_id: int
    nama: str
    role: str
    komisi: str
    jabatan: str
    ketersediaan: str
    kapasitas_maksimal: int
    spesialisasi: List[str] = Field(default_factory=list)
    kasus_aktif: int
    kasus_selesai: int
    kasus_terlambat: int
    kasus_terlambat_aktif: int
    kasus_prioritas_tinggi_kritis: int
    total_kasus_periode: int
    total_penugasan_historis: int
    utilisasi_persen: int
    avg_response_hours: Optional[float] = None
    avg_resolution_days: Optional[float] = None


class CommissionCaseDistributionItem(BaseModel):
    """Case workload breakdown grouped by Commission (`profil_pengurus.komisi`)."""

    komisi: str
    jumlah_anggota: int
    kasus_aktif: int
    kasus_selesai: int
    kasus_terlambat: int


class CaseProgressBreakdownItem(BaseModel):
    """Case resolution progression grouped by operational case `status`."""

    status: str
    jumlah: int


class DashboardTeamResponse(BaseModel):
    """Consolidated team workload & progression payload for `GET /api/v1/dashboard/team`."""

    period_key: str
    filters: DashboardFilterContext
    unassigned_active_count: int
    team: List[TeamMemberWorkloadItem]
    distribusi_komisi: List[CommissionCaseDistributionItem]
    distribusi_unit_tujuan: List[TargetUnitDistributionItem]
    perkembangan_penyelesaian: List[CaseProgressBreakdownItem]
    aktivitas_penanganan_terbaru: List[DashboardRecentActivityItem]
    generated_at: datetime
