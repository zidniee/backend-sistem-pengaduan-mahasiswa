"""Business service orchestrating Dashboard Summary & Team aggregations."""

from datetime import date, datetime, timezone
from typing import Dict, List, Optional, Tuple

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import BadRequestException
from app.core.period import parse_utc_period
from app.modules.aspirations.models import StatusAspirasi, UrgensiAspirasi
from app.modules.classification.ml.pipeline import default_model_registry
from app.modules.classification.services.classification_service import ClassificationService
from app.modules.dashboard.repository import DashboardRepository
from app.modules.dashboard.schemas import (
    AspirationSummaryCounts,
    AttentionCaseItem,
    CaseProgressBreakdownItem,
    CaseSummaryCounts,
    CategoryDistributionItem,
    CommissionCaseDistributionItem,
    DashboardFilterContext,
    DashboardKpiMetrics,
    DashboardMlPredictionPreviewItem,
    DashboardMlValidationPreviewItem,
    DashboardRecentActivityItem,
    DashboardSummaryResponse,
    DashboardTeamResponse,
    MlPredictionDistributions,
    MlSummaryCounts,
    MlTargetDistributionBucket,
    MonthlyTrendPoint,
    StatusPipelineStageItem,
    StudentSatisfactionSummary,
    TargetUnitDistributionItem,
    TeamMemberWorkloadItem,
    UpcomingAgendaItem,
    UrgencyDistributionItem,
)
from app.modules.users.models import KetersediaanPengurus
from app.modules.workflow.models import RiwayatStatus
from app.modules.workflow.service import WorkflowService

_DEFAULT_KOMISI = "Komisi I (Advokasi & Pengawasan)"
_DEFAULT_CAPACITY = 8


class DashboardService:
    """Service layer for Commission I Dashboard Summary and Team workload analytics."""

    @staticmethod
    def _parse_period(raw_period: Optional[str]) -> Tuple[str, Optional[datetime], Optional[datetime]]:
        return parse_utc_period(raw_period, allow_empty_as_all=True)

    @classmethod
    def _resolve_time_bounds(
        cls,
        *,
        period: Optional[str],
        date_from: Optional[date],
        date_to: Optional[date],
    ) -> Tuple[str, Optional[datetime], Optional[datetime]]:
        period_key, p_start, p_end = cls._parse_period(period)
        if period_key != "all" and (date_from is not None or date_to is not None):
            raise BadRequestException(
                message="Kombinasi period selain 'all' tidak boleh digabungkan dengan date_from/date_to.",
                code="INVALID_FILTER_COMBINATION",
            )
        if date_from is not None or date_to is not None:
            d_start, d_end = WorkflowService._parse_date_range(date_from, date_to, label="tanggal")
            utc_start = d_start.replace(tzinfo=timezone.utc) if d_start is not None else None
            utc_end = d_end.replace(tzinfo=timezone.utc) if d_end is not None else None
            return period_key, utc_start, utc_end
        return period_key, p_start, p_end

    @staticmethod
    def _build_month_keys(now_utc: datetime, range_months: int) -> List[str]:
        total_months = now_utc.year * 12 + (now_utc.month - 1)
        months: List[str] = []
        for offset in range(range_months - 1, -1, -1):
            idx = total_months - offset
            y, m0 = divmod(idx, 12)
            months.append(f"{y:04d}-{m0 + 1:02d}")
        return months

    @staticmethod
    def _serialize_recent_activities(
        rows: List[RiwayatStatus],
    ) -> List[DashboardRecentActivityItem]:
        items: List[DashboardRecentActivityItem] = []
        for r in rows:
            if r.aspirasi is None:
                continue
            aktor_nama = r.pengguna.nama if r.pengguna is not None else "Sistem"
            aktor_role = (
                (r.pengguna.peran.value if hasattr(r.pengguna.peran, "value") else str(r.pengguna.peran))
                if r.pengguna is not None
                else "system"
            )
            items.append(
                DashboardRecentActivityItem(
                    id=int(r.id),
                    aspirasi_id=int(r.aspirasi_id),
                    kode_pelacakan=r.aspirasi.kode_pelacakan,
                    nomor_kasus=r.aspirasi.nomor_kasus,
                    status=r.status.value,
                    status_verifikasi=r.status_verifikasi,
                    aksi_label=r.aksi_label or r.status.value,
                    aktor_nama=aktor_nama,
                    aktor_role=aktor_role,
                    tampil_publik=bool(r.tampil_publik),
                    created_at=r.created_at,
                )
            )
        return items

    @classmethod
    async def get_summary(
        cls,
        session: AsyncSession,
        *,
        period: Optional[str] = "all",
        range_months: int = 6,
        date_from: Optional[date] = None,
        date_to: Optional[date] = None,
        kategori_id: Optional[int] = None,
        urgensi: Optional[str] = None,
        unit_tujuan: Optional[str] = None,
        status: Optional[str] = None,
    ) -> DashboardSummaryResponse:
        now_utc = datetime.now(timezone.utc)
        period_key, period_start, period_end = cls._resolve_time_bounds(
            period=period,
            date_from=date_from,
            date_to=date_to,
        )
        parsed_urgensi = WorkflowService._parse_enum_filter(
            urgensi,
            UrgensiAspirasi,
            "INVALID_URGENCY_FILTER",
            "urgensi",
        )
        parsed_status = WorkflowService._parse_enum_filter(
            status,
            StatusAspirasi,
            "INVALID_STATUS_FILTER",
            "status",
        )
        parsed_unit_spec = await WorkflowService._resolve_unit_filter_async(
            session,
            unit_tujuan,
        )
        parsed_unit = parsed_unit_spec.label if parsed_unit_spec is not None else None

        core = await DashboardRepository.get_summary_core_aggregates(
            session,
            now_utc=now_utc,
            period_start=period_start,
            period_end=period_end,
            kategori_id=kategori_id,
            urgensi=parsed_urgensi,
            unit_tujuan=parsed_unit_spec,
            status=parsed_status,
        )
        survey_count, survey_avg = await DashboardRepository.get_survey_aggregate(
            session,
            period_start=period_start,
            period_end=period_end,
            kategori_id=kategori_id,
            urgensi=parsed_urgensi,
            unit_tujuan=parsed_unit_spec,
            status=parsed_status,
        )
        dists = await DashboardRepository.get_distributions(
            session,
            period_start=period_start,
            period_end=period_end,
            kategori_id=kategori_id,
            urgensi=parsed_urgensi,
            unit_tujuan=parsed_unit_spec,
            status=parsed_status,
        )

        month_keys = cls._build_month_keys(now_utc, range_months)
        first_y, first_m = (int(x) for x in month_keys[0].split("-"))
        window_start = datetime(first_y, first_m, 1, 0, 0, 0, tzinfo=timezone.utc)
        intake_by_m, closed_by_m = await DashboardRepository.get_monthly_trends(
            session,
            window_start_utc=window_start,
            window_end_utc=now_utc,
            kategori_id=kategori_id,
            urgensi=parsed_urgensi,
            unit_tujuan=parsed_unit_spec,
            status=parsed_status,
        )
        ml_counts = await DashboardRepository.get_ml_summary(
            session,
            period_start=period_start,
            period_end=period_end,
            kategori_id=kategori_id,
            urgensi=parsed_urgensi,
            unit_tujuan=parsed_unit_spec,
            status=parsed_status,
        )
        ml_dists = await DashboardRepository.get_ml_distributions(
            session,
            period_start=period_start,
            period_end=period_end,
            kategori_id=kategori_id,
            urgensi=parsed_urgensi,
            unit_tujuan=parsed_unit_spec,
            status=parsed_status,
        )
        recent_ml_pred_rows = await DashboardRepository.get_recent_ml_predictions(
            session,
            period_start=period_start,
            period_end=period_end,
            kategori_id=kategori_id,
            urgensi=parsed_urgensi,
            unit_tujuan=parsed_unit_spec,
            status=parsed_status,
            limit=5,
        )
        recent_ml_val_rows = await DashboardRepository.get_recent_ml_validations(
            session,
            period_start=period_start,
            period_end=period_end,
            kategori_id=kategori_id,
            urgensi=parsed_urgensi,
            unit_tujuan=parsed_unit_spec,
            status=parsed_status,
            limit=5,
        )
        attention_rows = await DashboardRepository.get_top_attention_cases(
            session,
            now_utc=now_utc,
            period_start=period_start,
            period_end=period_end,
            kategori_id=kategori_id,
            urgensi=parsed_urgensi,
            unit_tujuan=parsed_unit_spec,
            status=parsed_status,
            limit=5,
        )
        recent_rows = await DashboardRepository.get_recent_activities(
            session,
            cases_only=False,
            limit=10,
        )
        agenda_rows = await DashboardRepository.get_upcoming_agendas(
            session,
            today_utc=now_utc.date(),
            limit=5,
        )

        menunggu = int(core["menunggu_verifikasi"])
        butuh_info = int(core["butuh_info"])
        diterima_non_kasus = int(core["diterima_non_kasus"])
        ditolak = int(core["ditolak"])
        total_kasus = int(core["total_kasus"])
        kasus_selesai = int(core["kasus_selesai"])
        escalated_cnt = int(core["escalated_cases_count"])

        fast_resp = (
            round(float(core["fast_response_hours"]), 2)
            if core["fast_response_hours"] is not None
            else None
        )
        avg_res_days = (
            round(float(core["avg_resolution_days"]), 2)
            if core["avg_resolution_days"] is not None
            else None
        )
        res_rate = round((kasus_selesai / total_kasus) * 100.0, 2) if total_kasus > 0 else 0.0
        esc_rate = round((escalated_cnt / total_kasus) * 100.0, 2) if total_kasus > 0 else 0.0

        urg_map: Dict[str, tuple[int, int]] = {}
        for u_row in dists["urgencies"]:
            u_val = (
                u_row["urgensi"].value
                if hasattr(u_row["urgensi"], "value")
                else str(u_row["urgensi"])
            )
            urg_map[u_val] = (int(u_row["jumlah_aspirasi"]), int(u_row["jumlah_kasus"]))

        attention_items: List[AttentionCaseItem] = []
        for c_row in attention_rows:
            sla_naive = (
                c_row.tenggat_sla.astimezone(timezone.utc)
                if (c_row.tenggat_sla is not None and c_row.tenggat_sla.tzinfo is not None)
                else (
                    c_row.tenggat_sla.replace(tzinfo=timezone.utc)
                    if c_row.tenggat_sla is not None
                    else None
                )
            )
            is_overdue = bool(sla_naive is not None and now_utc > sla_naive)
            attention_items.append(
                AttentionCaseItem(
                    id=int(c_row.id),
                    kode_pelacakan=c_row.kode_pelacakan,
                    nomor_kasus=c_row.nomor_kasus or "",
                    judul=c_row.judul,
                    kategori_nama=c_row.kategori.nama if c_row.kategori is not None else None,
                    unit_tujuan=c_row.unit_tujuan,
                    urgensi=c_row.urgensi.value,
                    status=c_row.status.value,
                    dieskalasi=bool(c_row.dieskalasi),
                    is_overdue=is_overdue,
                    tenggat_sla=c_row.tenggat_sla,
                    penanggung_jawab_nama=(
                        c_row.penanggung_jawab.nama if c_row.penanggung_jawab is not None else None
                    ),
                    created_at=c_row.created_at,
                )
            )

        ml_urg_map: Dict[str, int] = {}
        for u_row in ml_dists["urgencies"]:
            u_raw = u_row["urgensi"]
            u_val = u_raw.value if hasattr(u_raw, "value") else str(u_raw)
            ml_urg_map[u_val] = int(u_row["jumlah"] or 0)

        recent_ml_predictions: List[DashboardMlPredictionPreviewItem] = []
        for p_row in recent_ml_pred_rows:
            asp = p_row.aspirasi
            if asp is None:
                continue
            pred_unit_name = (
                p_row.prediksi_unit_tujuan_ref.nama
                if p_row.prediksi_unit_tujuan_ref is not None
                else p_row.prediksi_unit_tujuan
            )
            recent_ml_predictions.append(
                DashboardMlPredictionPreviewItem(
                    id=int(p_row.id),
                    aspirasi_id=int(p_row.aspirasi_id),
                    kode_pelacakan=asp.kode_pelacakan,
                    judul=asp.judul,
                    prediksi_kategori_id=p_row.prediksi_kategori_id,
                    prediksi_kategori_nama=(
                        p_row.prediksi_kategori.nama
                        if p_row.prediksi_kategori is not None
                        else None
                    ),
                    prediksi_urgensi=(
                        p_row.prediksi_urgensi.value
                        if p_row.prediksi_urgensi is not None
                        else None
                    ),
                    prediksi_unit_tujuan_id=p_row.prediksi_unit_tujuan_id,
                    prediksi_unit_tujuan=pred_unit_name,
                    final_kategori_nama=(
                        asp.kategori.nama if asp.kategori is not None else None
                    ),
                    final_urgensi=asp.urgensi.value if asp.urgensi is not None else None,
                    final_unit_tujuan=asp.unit_tujuan,
                    status_inferensi=p_row.status_inferensi.value,
                    status_validasi=p_row.status_validasi.value,
                    model_version=p_row.model_version,
                    pesan_error_ringkas=p_row.pesan_error_ringkas,
                    created_at=p_row.created_at,
                )
            )

        recent_ml_validations: List[DashboardMlValidationPreviewItem] = []
        for v_row in recent_ml_val_rows:
            asp = v_row.aspirasi
            if asp is None:
                continue
            val_user = v_row.pengguna
            val_role = (
                (val_user.peran.value if hasattr(val_user.peran, "value") else str(val_user.peran))
                if val_user is not None
                else None
            )
            recent_ml_validations.append(
                DashboardMlValidationPreviewItem(
                    id=int(v_row.id),
                    aspirasi_id=int(v_row.aspirasi_id),
                    prediksi_ml_id=v_row.prediksi_ml_id,
                    kode_pelacakan=asp.kode_pelacakan,
                    judul=asp.judul,
                    keputusan=v_row.keputusan.value,
                    sumber_mode=v_row.sumber_mode.value,
                    final_kategori_nama=(
                        v_row.final_kategori.nama
                        if v_row.final_kategori is not None
                        else None
                    ),
                    final_urgensi=v_row.final_urgensi.value,
                    final_unit_tujuan=v_row.final_unit_tujuan,
                    validator_nama=val_user.nama if val_user is not None else None,
                    validator_role=val_role,
                    created_at=v_row.created_at,
                )
            )

        return DashboardSummaryResponse(
            period_key=period_key,
            range_months=range_months,
            filters=DashboardFilterContext(
                period=period_key,
                date_from=date_from.isoformat() if date_from is not None else None,
                date_to=date_to.isoformat() if date_to is not None else None,
                kategori_id=kategori_id,
                urgensi=parsed_urgensi.value if parsed_urgensi is not None else None,
                unit_tujuan=parsed_unit,
                status=parsed_status.value if parsed_status is not None else None,
            ),
            ringkasan_aspirasi=AspirationSummaryCounts(
                total_aspirasi=int(core["total_aspirasi"]),
                aspirasi_masuk_periode=int(core["aspirasi_masuk_periode"]),
                aspirasi_menunggu_verifikasi=menunggu,
                aspirasi_butuh_info=butuh_info,
                aspirasi_dalam_verifikasi=menunggu + butuh_info,
                aspirasi_diterima_non_kasus=diterima_non_kasus,
                aspirasi_diterima_total=diterima_non_kasus + total_kasus,
                aspirasi_ditolak=ditolak,
            ),
            ringkasan_kasus=CaseSummaryCounts(
                total_kasus=total_kasus,
                kasus_aktif=int(core["kasus_aktif"]),
                kasus_ditinjau=int(core["kasus_ditinjau"]),
                kasus_ditindaklanjuti=int(core["kasus_ditindaklanjuti"]),
                kasus_menunggu_tanggapan=int(core["kasus_menunggu_tanggapan"]),
                kasus_selesai=kasus_selesai,
                kasus_terlambat=int(core["kasus_terlambat"]),
                kasus_terlambat_aktif=int(core["kasus_terlambat_aktif"]),
            ),
            kpi=DashboardKpiMetrics(
                fast_response_hours=fast_resp,
                resolution_rate_percent=res_rate,
                avg_resolution_days=avg_res_days,
                escalation_rate_percent=esc_rate,
                escalated_cases_count=escalated_cnt,
            ),
            kepuasan_mahasiswa=StudentSatisfactionSummary(
                available=survey_count > 0,
                avg_score=survey_avg,
                respondent_count=survey_count,
            ),
            alur_status=[
                StatusPipelineStageItem(
                    stage_key="menunggu_verifikasi",
                    label="Menunggu Verifikasi & Info",
                    jumlah=menunggu + butuh_info,
                ),
                StatusPipelineStageItem(
                    stage_key="diterima_non_kasus",
                    label="Diterima (Non-Kasus)",
                    jumlah=diterima_non_kasus,
                ),
                StatusPipelineStageItem(
                    stage_key="ditinjau",
                    label="Kasus Ditinjau",
                    jumlah=int(core["kasus_ditinjau"]),
                ),
                StatusPipelineStageItem(
                    stage_key="penanganan_aktif",
                    label="Ditindaklanjuti & Menunggu Unit",
                    jumlah=int(core["kasus_ditindaklanjuti"]) + int(core["kasus_menunggu_tanggapan"]),
                ),
                StatusPipelineStageItem(
                    stage_key="selesai",
                    label="Selesai / Ditutup",
                    jumlah=kasus_selesai,
                ),
            ],
            distribusi_kategori=[
                CategoryDistributionItem(
                    kategori_id=int(r["kategori_id"]) if r["kategori_id"] is not None else None,
                    kategori_nama=str(r["kategori_nama"]),
                    jumlah_aspirasi=int(r["jumlah_aspirasi"]),
                    jumlah_kasus=int(r["jumlah_kasus"]),
                )
                for r in dists["categories"]
            ],
            distribusi_urgensi=[
                UrgencyDistributionItem(
                    urgensi=u.value,
                    jumlah_aspirasi=urg_map.get(u.value, (0, 0))[0],
                    jumlah_kasus=urg_map.get(u.value, (0, 0))[1],
                )
                for u in UrgensiAspirasi
            ],
            distribusi_unit_tujuan=[
                TargetUnitDistributionItem(
                    unit_tujuan=str(r["unit_tujuan"]),
                    jumlah_aspirasi=int(r["jumlah_aspirasi"]),
                    jumlah_kasus=int(r["jumlah_kasus"]),
                )
                for r in dists["target_units"]
            ],
            tren_bulanan=[
                MonthlyTrendPoint(
                    bulan=m_key,
                    aspirasi_masuk=intake_by_m.get(m_key, 0),
                    kasus_selesai=closed_by_m.get(m_key, 0),
                )
                for m_key in month_keys
            ],
            rekap_ml=MlSummaryCounts(**ml_counts),
            ml_readiness=ClassificationService.build_model_readiness(default_model_registry),
            distribusi_prediksi_ml=MlPredictionDistributions(
                kategori=[
                    MlTargetDistributionBucket(
                        kategori_id=(
                            int(r["kategori_id"]) if r["kategori_id"] is not None else None
                        ),
                        label=str(r["label"]),
                        jumlah=int(r["jumlah"] or 0),
                    )
                    for r in ml_dists["categories"]
                ],
                urgensi=[
                    MlTargetDistributionBucket(
                        label=u.value,
                        jumlah=ml_urg_map.get(u.value, 0),
                    )
                    for u in UrgensiAspirasi
                ],
                unit_tujuan=[
                    MlTargetDistributionBucket(
                        label=str(r["label"]),
                        jumlah=int(r["jumlah"] or 0),
                    )
                    for r in ml_dists["target_units"]
                ],
            ),
            prediksi_ml_terbaru=recent_ml_predictions,
            validasi_ml_terbaru=recent_ml_validations,
            top_kasus_perhatian=attention_items,
            aktivitas_terbaru=cls._serialize_recent_activities(recent_rows),
            agenda_mendatang=[
                UpcomingAgendaItem(
                    id=int(a.id),
                    judul=a.judul,
                    jenis=a.jenis,
                    tanggal=a.tanggal.isoformat(),
                    waktu_label=a.waktu_label,
                    lokasi=a.lokasi,
                    penyelenggara=a.penyelenggara,
                    status=a.status.value,
                )
                for a in agenda_rows
            ],
            generated_at=now_utc,
        )

    @classmethod
    async def get_team_overview(
        cls,
        session: AsyncSession,
        *,
        period: Optional[str] = "all",
        date_from: Optional[date] = None,
        date_to: Optional[date] = None,
        kategori_id: Optional[int] = None,
        urgensi: Optional[str] = None,
        unit_tujuan: Optional[str] = None,
    ) -> DashboardTeamResponse:
        now_utc = datetime.now(timezone.utc)
        period_key, period_start, period_end = cls._resolve_time_bounds(
            period=period,
            date_from=date_from,
            date_to=date_to,
        )
        parsed_urgensi = WorkflowService._parse_enum_filter(
            urgensi,
            UrgensiAspirasi,
            "INVALID_URGENCY_FILTER",
            "urgensi",
        )
        parsed_unit_spec = await WorkflowService._resolve_unit_filter_async(
            session,
            unit_tujuan,
        )
        parsed_unit = parsed_unit_spec.label if parsed_unit_spec is not None else None

        staff_users = await DashboardRepository.get_active_commission_staff(session)
        agg = await DashboardRepository.get_team_workload_aggregates(
            session,
            now_utc=now_utc,
            period_start=period_start,
            period_end=period_end,
            kategori_id=kategori_id,
            urgensi=parsed_urgensi,
            unit_tujuan=parsed_unit_spec,
        )
        recent_case_activities = await DashboardRepository.get_recent_activities(
            session,
            cases_only=True,
            limit=10,
        )

        active_by_pic = agg["active_by_pic"]
        perf_by_pic = agg["perf_by_pic"]
        hist_assign_by_pic = agg["hist_assign_by_pic"]

        team_items: List[TeamMemberWorkloadItem] = []
        commission_acc: Dict[str, Dict[str, int]] = {}

        for user in staff_users:
            uid = int(user.id)
            profile = (
                user.profil_pengurus
                if (user.profil_pengurus is not None and user.profil_pengurus.deleted_at is None)
                else None
            )
            komisi = profile.komisi if profile is not None else _DEFAULT_KOMISI
            role_val = user.peran.value if hasattr(user.peran, "value") else str(user.peran)
            jabatan = (
                profile.jabatan
                if profile is not None
                else ("Ketua Komisi I" if role_val == "koordinator" else "Anggota Komisi I")
            )
            ketersediaan = (
                profile.ketersediaan.value
                if profile is not None
                else KetersediaanPengurus.TERSEDIA.value
            )
            kapasitas = int(profile.kapasitas_maksimal) if profile is not None else _DEFAULT_CAPACITY
            spesialisasi = list(profile.spesialisasi_json or []) if profile is not None else []

            act = active_by_pic.get(uid, {})
            kasus_aktif = int(act.get("kasus_aktif", 0))
            kasus_terlambat_aktif = int(act.get("kasus_terlambat_aktif", 0))

            perf = perf_by_pic.get(uid, {})
            kasus_selesai = int(perf.get("kasus_selesai", 0))
            kasus_terlambat = int(perf.get("kasus_terlambat", 0))
            kasus_high_crit = int(perf.get("kasus_prioritas_tinggi_kritis", 0))
            total_kasus_periode = int(perf.get("total_kasus_periode", 0))
            avg_resp = (
                round(float(perf["avg_response_hours"]), 2)
                if perf.get("avg_response_hours") is not None
                else None
            )
            avg_res = (
                round(float(perf["avg_resolution_days"]), 2)
                if perf.get("avg_resolution_days") is not None
                else None
            )
            utilisasi = min(100, round((kasus_aktif / kapasitas) * 100)) if kapasitas > 0 else 0

            team_items.append(
                TeamMemberWorkloadItem(
                    pengguna_id=uid,
                    nama=user.nama,
                    role=role_val,
                    komisi=komisi,
                    jabatan=jabatan,
                    ketersediaan=ketersediaan,
                    kapasitas_maksimal=kapasitas,
                    spesialisasi=spesialisasi,
                    kasus_aktif=kasus_aktif,
                    kasus_selesai=kasus_selesai,
                    kasus_terlambat=kasus_terlambat,
                    kasus_terlambat_aktif=kasus_terlambat_aktif,
                    kasus_prioritas_tinggi_kritis=kasus_high_crit,
                    total_kasus_periode=total_kasus_periode,
                    total_penugasan_historis=int(hist_assign_by_pic.get(uid, 0)),
                    utilisasi_persen=utilisasi,
                    avg_response_hours=avg_resp,
                    avg_resolution_days=avg_res,
                )
            )

            bucket = commission_acc.setdefault(
                komisi,
                {
                    "jumlah_anggota": 0,
                    "kasus_aktif": 0,
                    "kasus_selesai": 0,
                    "kasus_terlambat": 0,
                },
            )
            bucket["jumlah_anggota"] += 1
            bucket["kasus_aktif"] += kasus_aktif
            bucket["kasus_selesai"] += kasus_selesai
            bucket["kasus_terlambat"] += kasus_terlambat

        progress_map: Dict[str, int] = agg["progress_by_status"]
        ordered_case_statuses = (
            StatusAspirasi.DITINJAU.value,
            StatusAspirasi.DITINDAKLANJUTI.value,
            StatusAspirasi.MENUNGGU_TANGGAPAN.value,
            StatusAspirasi.SELESAI.value,
        )

        return DashboardTeamResponse(
            period_key=period_key,
            filters=DashboardFilterContext(
                period=period_key,
                date_from=date_from.isoformat() if date_from is not None else None,
                date_to=date_to.isoformat() if date_to is not None else None,
                kategori_id=kategori_id,
                urgensi=parsed_urgensi.value if parsed_urgensi is not None else None,
                unit_tujuan=parsed_unit,
                status=None,
            ),
            unassigned_active_count=int(agg["unassigned_active_count"]),
            team=team_items,
            distribusi_komisi=[
                CommissionCaseDistributionItem(
                    komisi=komisi_name,
                    jumlah_anggota=counts["jumlah_anggota"],
                    kasus_aktif=counts["kasus_aktif"],
                    kasus_selesai=counts["kasus_selesai"],
                    kasus_terlambat=counts["kasus_terlambat"],
                )
                for komisi_name, counts in sorted(commission_acc.items())
            ],
            distribusi_unit_tujuan=[
                TargetUnitDistributionItem(**row) for row in agg["unit_distribution"]
            ],
            perkembangan_penyelesaian=[
                CaseProgressBreakdownItem(
                    status=st,
                    jumlah=int(progress_map.get(st, 0)),
                )
                for st in ordered_case_statuses
            ],
            aktivitas_penanganan_terbaru=cls._serialize_recent_activities(recent_case_activities),
            generated_at=now_utc,
        )
