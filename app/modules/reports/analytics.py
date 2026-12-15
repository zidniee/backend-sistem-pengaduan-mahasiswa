"""AnalyticsCore: unified KPI, comparison, chart, and privacy-safe row transformer."""

from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.advocacy.models import ModePrivasiEkspor
from app.modules.aspirations.models import ModeIdentitas, StatusAspirasi, StatusVerifikasi
from app.modules.reports.repository import ReportsRepository
from app.modules.reports.schemas import (
    ReportChartItem,
    ReportChartSeries,
    ReportKpiComparison,
    ReportKpiItem,
    ReportTableColumn,
    ReportType,
    ResolvedReportContext,
)

REDACTED_SECRET_NARRATIVE = "[Disensor — Kasus Rahasia]"
ANONYMOUS_LABEL = "Anonim (Dilindungi)"

_VERIFICATION_STATUS_LABELS: Dict[str, str] = {
    StatusVerifikasi.MENUNGGU_VERIFIKASI.value: "Menunggu Verifikasi",
    StatusVerifikasi.BUTUH_INFO.value: "Perlu Info Tambahan",
    StatusVerifikasi.DITERIMA.value: "Diterima (Non-Kasus)",
    StatusVerifikasi.DITERUSKAN_KASUS.value: "Diteruskan ke Kasus",
    StatusVerifikasi.DITOLAK.value: "Ditolak",
}
_ML_VALIDATION_LABELS: Dict[str, str] = {
    "pending": "Menunggu Validasi",
    "approved": "Disetujui Pengurus",
    "corrected": "Dikoreksi Pengurus",
}
_GRANULARITY_LABELS: Dict[str, str] = {
    "day": "Harian",
    "week": "Mingguan",
    "month": "Bulanan",
}

_REPORT_METADATA: Dict[ReportType, Tuple[str, str]] = {
    ReportType.REKAP_ASPIRASI: (
        "Laporan Rekapitulasi Aspirasi Mahasiswa",
        "Analisis penerimaan, karakteristik isu, verifikasi awal, dan rekomendasi klasifikasi.",
    ),
    ReportType.REKAP_KASUS: (
        "Laporan Rekapitulasi Kasus Operasional",
        "Analisis penanganan aspirasi yang diteruskan menjadi kasus, penanggung jawab, dan status tenggat.",
    ),
    ReportType.KINERJA_SLA: (
        "Laporan Evaluasi Kinerja SLA Penanganan Kasus",
        "Pengukuran kepatuhan tenggat waktu, kecepatan respons awal, dan durasi penyelesaian kasus.",
    ),
    ReportType.PEMETAAN_ISU: (
        "Laporan Pemetaan Isu & Rekomendasi Strategis",
        "Agregasi klaster isu dominan per kategori, unit tujuan, fakultas/lokasi, serta Bank Isu tanpa identitas pelapor.",
    ),
    ReportType.AKTIVITAS_ADVOKASI: (
        "Laporan Aktivitas Advokasi & Agenda Parlemen",
        "Rekapitulasi log audiensi kampus, aspirasi terkait, dan agenda kelembagaan Komisi I.",
    ),
}


@dataclass(frozen=True)
class CompiledReportAnalytics:
    """Single compiled analytics snapshot consumed identically by Preview and Exporters."""

    title: str
    description: str
    summary: Dict[str, Any]
    kpis: List[ReportKpiItem]
    charts: List[ReportChartItem]
    columns: List[ReportTableColumn]


def _enum_str(val: Any) -> Optional[str]:
    if val is None:
        return None
    return val.value if hasattr(val, "value") else str(val)


def _utc_iso(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _compare(
    current: Optional[float],
    previous: Optional[float],
    previous_label: Optional[str],
) -> Optional[ReportKpiComparison]:
    if previous_label is None or current is None or previous is None:
        return None
    delta = round(current - previous, 2)
    delta_pct = round(((current - previous) / previous) * 100.0, 2) if previous != 0 else None
    return ReportKpiComparison(
        previous_period_label=previous_label,
        previous_value=round(previous, 2),
        delta=delta,
        delta_percent=delta_pct,
    )


def _compute_case_sla_status(
    *,
    status_val: str,
    tenggat_sla: Optional[datetime],
    selesai_pada: Optional[datetime],
    now_utc: datetime,
) -> str:
    if tenggat_sla is None:
        return "Tanpa Tenggat"
    sla_utc = (
        tenggat_sla.replace(tzinfo=timezone.utc)
        if tenggat_sla.tzinfo is None
        else tenggat_sla.astimezone(timezone.utc)
    )
    if status_val == StatusAspirasi.SELESAI.value:
        if selesai_pada is None:
            return "Sesuai SLA"
        done_utc = (
            selesai_pada.replace(tzinfo=timezone.utc)
            if selesai_pada.tzinfo is None
            else selesai_pada.astimezone(timezone.utc)
        )
        return "Melewati SLA" if done_utc > sla_utc else "Sesuai SLA"
    # Active cases are only breached once SLA deadline has strictly passed
    return "Melewati SLA" if sla_utc < now_utc else "Dalam Batas"


def _resolve_reporter_identity_cell(
    row: Dict[str, Any],
    privacy_mode: ModePrivasiEkspor,
) -> Optional[str]:
    """Never reveal identity on standar-kelembagaan or when mode_identitas='anonim'."""
    if privacy_mode != ModePrivasiEkspor.AUDIT_INTERNAL:
        return None
    mode = row.get("mode_identitas")
    is_identified = (
        mode == ModeIdentitas.TERIDENTIFIKASI
        or _enum_str(mode) == ModeIdentitas.TERIDENTIFIKASI.value
    )
    if not is_identified:
        return ANONYMOUS_LABEL
    nama = (row.get("nama_pelapor") or "").strip()
    nim = (row.get("nim_pelapor") or "").strip()
    if nama and nim:
        return f"{nama} ({nim})"
    return nama or nim or "Teridentifikasi (Tanpa Atribut)"


class AnalyticsCore:
    """Computes KPIs, charts, columns, and sanitized table rows from one SQL context."""

    @staticmethod
    def get_table_columns(ctx: ResolvedReportContext) -> List[ReportTableColumn]:
        include_audit_id = (
            ctx.effective_privacy_mode == ModePrivasiEkspor.AUDIT_INTERNAL
            and ctx.report_type in (ReportType.REKAP_ASPIRASI, ReportType.REKAP_KASUS)
        )
        if ctx.report_type == ReportType.REKAP_ASPIRASI:
            cols = [
                ReportTableColumn(key="kode_pelacakan", label="Nomor Tiket"),
                ReportTableColumn(key="created_at", label="Tanggal Masuk (WIB)", data_type="datetime"),
                ReportTableColumn(key="kategori_nama", label="Kategori"),
                ReportTableColumn(key="urgensi", label="Tingkat Urgensi"),
                ReportTableColumn(key="unit_tujuan", label="Unit Tujuan"),
                ReportTableColumn(key="status_verifikasi", label="Status Verifikasi"),
                ReportTableColumn(key="hasil_klasifikasi", label="Hasil Klasifikasi"),
                ReportTableColumn(key="status", label="Status Tindak Lanjut"),
            ]
            if include_audit_id:
                cols.append(ReportTableColumn(key="pelapor_identitas", label="Identitas Pelapor (Audit)"))
            return cols

        if ctx.report_type == ReportType.REKAP_KASUS:
            cols = [
                ReportTableColumn(key="nomor_kasus", label="Nomor Kasus"),
                ReportTableColumn(key="tanggal_pembukaan", label="Tanggal Pembukaan (WIB)", data_type="datetime"),
                ReportTableColumn(key="kategori_nama", label="Kategori"),
                ReportTableColumn(key="urgensi", label="Urgensi"),
                ReportTableColumn(key="unit_tujuan", label="Unit Tujuan"),
                ReportTableColumn(key="penanggung_jawab_nama", label="Penanggung Jawab"),
                ReportTableColumn(key="status", label="Status Penanganan"),
                ReportTableColumn(key="tenggat_sla", label="Tenggat SLA (WIB)", data_type="datetime"),
                ReportTableColumn(key="status_sla", label="Status SLA"),
                ReportTableColumn(key="hasil_akhir", label="Hasil Akhir"),
            ]
            if include_audit_id:
                cols.append(ReportTableColumn(key="pelapor_identitas", label="Identitas Pelapor (Audit)"))
            return cols

        if ctx.report_type == ReportType.KINERJA_SLA:
            return [
                ReportTableColumn(key="nomor_kasus", label="Nomor Kasus"),
                ReportTableColumn(key="penanggung_jawab_nama", label="Penanggung Jawab"),
                ReportTableColumn(key="created_at", label="Waktu Masuk (WIB)", data_type="datetime"),
                ReportTableColumn(key="direspons_pertama_pada", label="Waktu Respons (WIB)", data_type="datetime"),
                ReportTableColumn(key="selesai_pada", label="Waktu Selesai (WIB)", data_type="datetime"),
                ReportTableColumn(key="durasi_penanganan_jam", label="Durasi (Jam)", data_type="number"),
                ReportTableColumn(key="tenggat_sla", label="Tenggat SLA (WIB)", data_type="datetime"),
                ReportTableColumn(key="status_kepatuhan_sla", label="Kepatuhan SLA"),
            ]

        if ctx.report_type == ReportType.PEMETAAN_ISU:
            return [
                ReportTableColumn(key="kategori_nama", label="Kategori Isu"),
                ReportTableColumn(key="jumlah_aspirasi", label="Jumlah Aspirasi Terkait", data_type="integer"),
                ReportTableColumn(key="urgensi", label="Tingkat Urgensi"),
                ReportTableColumn(key="unit_tujuan", label="Unit Tujuan"),
                ReportTableColumn(key="cakupan_kampus", label="Cakupan Kampus"),
                ReportTableColumn(key="rekomendasi_isu", label="Rekomendasi Isu"),
                ReportTableColumn(key="status_rekomendasi", label="Status Rekomendasi"),
            ]

        return [
            ReportTableColumn(key="judul", label="Judul Aktivitas"),
            ReportTableColumn(key="jenis_aktivitas", label="Jenis Aktivitas"),
            ReportTableColumn(key="tanggal", label="Tanggal", data_type="date"),
            ReportTableColumn(key="lokasi", label="Lokasi"),
            ReportTableColumn(key="unit_atau_penyelenggara", label="Unit Tujuan / Penyelenggara"),
            ReportTableColumn(key="status", label="Status"),
            ReportTableColumn(key="jumlah_aspirasi_terkait", label="Jumlah Aspirasi Terkait", data_type="integer"),
        ]

    @classmethod
    def format_rows(
        cls,
        ctx: ResolvedReportContext,
        raw_rows: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        """Project and apply strict privacy & narrative sanitization per report row."""
        formatted: List[Dict[str, Any]] = []
        now_utc = ctx.generated_at_utc
        privacy = ctx.effective_privacy_mode

        for row in raw_rows:
            is_secret = bool(row.get("is_rahasia"))
            if ctx.report_type == ReportType.REKAP_ASPIRASI:
                inf_status = _enum_str(row.get("ml_status_inferensi")) or "belum_diprediksi"
                val_status = _enum_str(row.get("ml_status_validasi"))
                ml_unit = row.get("ml_unit_tujuan") or "-"
                ml_urg = _enum_str(row.get("ml_urgensi")) or "-"
                if inf_status == "berhasil":
                    val_label = _ML_VALIDATION_LABELS.get(val_status or "pending", "Menunggu Validasi")
                    cls_text = f"{ml_urg} | {ml_unit} ({val_label})"
                elif inf_status == "gagal":
                    cls_text = "Klasifikasi Manual / Perlu Ulang"
                else:
                    cls_text = "Belum Diklasifikasikan"
                raw_verif = _enum_str(row.get("status_verifikasi"))
                item: Dict[str, Any] = {
                    "kode_pelacakan": row["kode_pelacakan"],
                    "created_at": _utc_iso(row.get("created_at")),
                    "kategori_nama": row.get("kategori_nama") or "Belum Dikategorikan",
                    "urgensi": _enum_str(row.get("urgensi")),
                    "unit_tujuan": row.get("unit_tujuan") or "Belum Ditentukan",
                    "status_verifikasi": _VERIFICATION_STATUS_LABELS.get(raw_verif or "", raw_verif or "-"),
                    "hasil_klasifikasi": cls_text,
                    "status": _enum_str(row.get("status")),
                }
                if privacy == ModePrivasiEkspor.AUDIT_INTERNAL:
                    item["pelapor_identitas"] = _resolve_reporter_identity_cell(row, privacy)
                formatted.append(item)

            elif ctx.report_type == ReportType.REKAP_KASUS:
                status_val = _enum_str(row.get("status")) or ""
                sla_status = _compute_case_sla_status(
                    status_val=status_val,
                    tenggat_sla=row.get("tenggat_sla"),
                    selesai_pada=row.get("selesai_pada"),
                    now_utc=now_utc,
                )
                raw_outcome = row.get("hasil_akhir")
                safe_outcome = REDACTED_SECRET_NARRATIVE if is_secret else raw_outcome
                item = {
                    "nomor_kasus": row.get("nomor_kasus"),
                    "tanggal_pembukaan": _utc_iso(row.get("dipromosikan_pada") or row.get("created_at")),
                    "kategori_nama": row.get("kategori_nama") or "Belum Dikategorikan",
                    "urgensi": _enum_str(row.get("urgensi")),
                    "unit_tujuan": row.get("unit_tujuan") or "Belum Ditentukan",
                    "penanggung_jawab_nama": row.get("penanggung_jawab_nama") or "Belum Ditugaskan",
                    "status": status_val,
                    "tenggat_sla": _utc_iso(row.get("tenggat_sla")),
                    "status_sla": sla_status,
                    "hasil_akhir": safe_outcome,
                }
                if privacy == ModePrivasiEkspor.AUDIT_INTERNAL:
                    item["pelapor_identitas"] = _resolve_reporter_identity_cell(row, privacy)
                formatted.append(item)

            elif ctx.report_type == ReportType.KINERJA_SLA:
                status_val = _enum_str(row.get("status")) or ""
                sla_status = _compute_case_sla_status(
                    status_val=status_val,
                    tenggat_sla=row.get("tenggat_sla"),
                    selesai_pada=row.get("selesai_pada"),
                    now_utc=now_utc,
                )
                created_dt = row.get("created_at")
                closed_dt = row.get("selesai_pada")
                dur_hours: Optional[float] = None
                if created_dt is not None and closed_dt is not None and status_val == StatusAspirasi.SELESAI.value:
                    c_utc = created_dt.replace(tzinfo=timezone.utc) if created_dt.tzinfo is None else created_dt.astimezone(timezone.utc)
                    d_utc = closed_dt.replace(tzinfo=timezone.utc) if closed_dt.tzinfo is None else closed_dt.astimezone(timezone.utc)
                    dur_hours = round(max(0.0, (d_utc - c_utc).total_seconds() / 3600.0), 2)
                formatted.append(
                    {
                        "nomor_kasus": row.get("nomor_kasus"),
                        "penanggung_jawab_nama": row.get("penanggung_jawab_nama") or "Belum Ditugaskan",
                        "created_at": _utc_iso(created_dt),
                        "direspons_pertama_pada": _utc_iso(row.get("direspons_pertama_pada")),
                        "selesai_pada": _utc_iso(closed_dt),
                        "durasi_penanganan_jam": dur_hours,
                        "tenggat_sla": _utc_iso(row.get("tenggat_sla")),
                        "status_kepatuhan_sla": sla_status,
                    }
                )

            elif ctx.report_type == ReportType.PEMETAAN_ISU:
                kode = row.get("kode_rekomendasi")
                judul_rec = row.get("judul_rekomendasi")
                rec_display = f"[{kode}] {judul_rec}" if (kode and judul_rec) else (judul_rec or "Belum Ada Rekomendasi")
                formatted.append(
                    {
                        "kategori_nama": row.get("kategori_nama") or "Belum Dikategorikan",
                        "jumlah_aspirasi": int(row.get("jumlah_aspirasi") or 0),
                        "urgensi": _enum_str(row.get("urgensi")),
                        "unit_tujuan": row.get("unit_tujuan") or "Belum Ditentukan",
                        "cakupan_kampus": row.get("cakupan_kampus") or "Lintas Kampus UMS",
                        "rekomendasi_isu": rec_display,
                        "status_rekomendasi": _enum_str(row.get("status_rekomendasi")) or "Belum Diajukan",
                    }
                )

            else:
                tgl = row.get("tanggal")
                tgl_str = tgl.isoformat() if isinstance(tgl, (date, datetime)) else (str(tgl) if tgl else None)
                formatted.append(
                    {
                        "judul": row.get("judul"),
                        "jenis_aktivitas": row.get("jenis_aktivitas"),
                        "tanggal": tgl_str,
                        "lokasi": row.get("lokasi") or "-",
                        "unit_atau_penyelenggara": row.get("unit_atau_penyelenggara") or "-",
                        "status": row.get("status"),
                        "jumlah_aspirasi_terkait": int(row.get("jumlah_aspirasi_terkait") or 0),
                    }
                )

        return formatted

    @classmethod
    async def compile_analytics(
        cls,
        session: AsyncSession,
        ctx: ResolvedReportContext,
    ) -> CompiledReportAnalytics:
        title, description = _REPORT_METADATA[ctx.report_type]
        columns = cls.get_table_columns(ctx)
        has_prev = ctx.previous_start_utc is not None and ctx.previous_end_utc is not None

        if ctx.report_type == ReportType.REKAP_ASPIRASI:
            cur = await ReportsRepository.get_rekap_aspirasi_metrics(
                session, ctx, start_utc=ctx.period_start_utc, end_utc=ctx.period_end_utc
            )
            prev = (
                await ReportsRepository.get_rekap_aspirasi_metrics(
                    session, ctx, start_utc=ctx.previous_start_utc, end_utc=ctx.previous_end_utc
                )
                if has_prev
                else None
            )
            ch = await ReportsRepository.get_rekap_aspirasi_charts(session, ctx)
            ml = ch["ml_summary"]
            kpis = [
                ReportKpiItem(
                    key="total_aspirasi",
                    label="Total Aspirasi",
                    value=float(cur["total_aspirasi"]),
                    unit="aspirasi",
                    formula="Seluruh aspirasi aktif yang masuk pada periode terpilih",
                    numerator=cur["total_aspirasi"],
                    denominator=cur["total_aspirasi"],
                    comparison=_compare(float(cur["total_aspirasi"]), float(prev["total_aspirasi"]) if prev else None, ctx.previous_period_label),
                ),
                ReportKpiItem(
                    key="aspirasi_terverifikasi",
                    label="Aspirasi Terverifikasi",
                    value=float(cur["aspirasi_terverifikasi"]),
                    unit="aspirasi",
                    formula="Aspirasi yang diterima maupun diteruskan menjadi kasus aktif",
                    numerator=cur["aspirasi_terverifikasi"],
                    denominator=cur["total_aspirasi"],
                    comparison=_compare(float(cur["aspirasi_terverifikasi"]), float(prev["aspirasi_terverifikasi"]) if prev else None, ctx.previous_period_label),
                ),
                ReportKpiItem(
                    key="aspirasi_diteruskan_kasus",
                    label="Diteruskan Menjadi Kasus",
                    value=float(cur["aspirasi_diteruskan_kasus"]),
                    unit="kasus",
                    formula="Aspirasi terverifikasi yang dipromosikan menjadi kasus operasional",
                    numerator=cur["aspirasi_diteruskan_kasus"],
                    denominator=cur["total_aspirasi"],
                    comparison=_compare(float(cur["aspirasi_diteruskan_kasus"]), float(prev["aspirasi_diteruskan_kasus"]) if prev else None, ctx.previous_period_label),
                ),
                ReportKpiItem(
                    key="aspirasi_belum_diverifikasi",
                    label="Belum Diverifikasi",
                    value=float(cur["aspirasi_belum_diverifikasi"]),
                    unit="aspirasi",
                    formula="Aspirasi yang masih menunggu verifikasi awal atau info tambahan",
                    numerator=cur["aspirasi_belum_diverifikasi"],
                    denominator=cur["total_aspirasi"],
                    comparison=_compare(float(cur["aspirasi_belum_diverifikasi"]), float(prev["aspirasi_belum_diverifikasi"]) if prev else None, ctx.previous_period_label),
                ),
            ]
            verif_chart_rows = [
                {
                    "label": _VERIFICATION_STATUS_LABELS.get(str(r.get("label") or ""), str(r.get("label") or "-")),
                    "total": int(r.get("total") or 0),
                }
                for r in ch["verification_statuses"]
            ]
            charts = [
                ReportChartItem(
                    key="aspiration_trend",
                    title=f"Tren Aspirasi Masuk ({_GRANULARITY_LABELS.get(ch['granularity'], ch['granularity'])})",
                    type="line",
                    description="Volume aspirasi masuk pada rentang waktu terpilih",
                    x_key="period",
                    series=[ReportChartSeries(key="total", label="Jumlah Aspirasi")],
                    data=ch["trend"],
                ),
                ReportChartItem(
                    key="category_distribution",
                    title="Distribusi Kategori Aspirasi",
                    type="bar",
                    description="Jumlah aspirasi per kategori",
                    x_key="label",
                    series=[ReportChartSeries(key="total", label="Jumlah")],
                    data=ch["categories"],
                ),
                ReportChartItem(
                    key="urgency_distribution",
                    title="Distribusi Tingkat Urgensi",
                    type="bar",
                    description="Jumlah aspirasi berdasarkan urgensi",
                    x_key="label",
                    series=[ReportChartSeries(key="total", label="Jumlah")],
                    data=ch["urgencies"],
                ),
                ReportChartItem(
                    key="verification_status_distribution",
                    title="Distribusi Status Verifikasi",
                    type="bar",
                    description="Sebaran status verifikasi awal aspirasi",
                    x_key="label",
                    series=[ReportChartSeries(key="total", label="Jumlah")],
                    data=verif_chart_rows,
                ),
                ReportChartItem(
                    key="target_unit_distribution",
                    title="Distribusi Unit Tujuan",
                    type="bar",
                    description="Sebaran unit atau biro tujuan UMS",
                    x_key="label",
                    series=[ReportChartSeries(key="total", label="Jumlah")],
                    data=ch["target_units"],
                ),
                ReportChartItem(
                    key="ml_vs_human_validation",
                    title="Klasifikasi Otomatis vs Validasi Pengurus",
                    type="bar",
                    description="Rekap rekomendasi klasifikasi otomatis dan peninjauan pengurus",
                    x_key="label",
                    series=[ReportChartSeries(key="total", label="Jumlah")],
                    data=[
                        {"label": "Klasifikasi Berhasil", "total": ml["inferensi_berhasil"]},
                        {"label": "Klasifikasi Gagal", "total": ml["inferensi_gagal"]},
                        {"label": "Menunggu Validasi", "total": ml["pending"]},
                        {"label": "Disetujui Pengurus", "total": ml["approved"]},
                        {"label": "Dikoreksi Pengurus", "total": ml["corrected"]},
                    ],
                ),
            ]
            summary = {
                **cur,
                "ml_summary": ml,
                "distribusi_kategori": ch["categories"],
                "distribusi_urgensi": ch["urgencies"],
                "distribusi_unit_tujuan": ch["target_units"],
            }
            return CompiledReportAnalytics(
                title=title, description=description, summary=summary, kpis=kpis, charts=charts, columns=columns
            )

        if ctx.report_type in (ReportType.REKAP_KASUS, ReportType.KINERJA_SLA):
            cur = await ReportsRepository.get_case_metrics(
                session, ctx, start_utc=ctx.period_start_utc, end_utc=ctx.period_end_utc
            )
            prev = (
                await ReportsRepository.get_case_metrics(
                    session, ctx, start_utc=ctx.previous_start_utc, end_utc=ctx.previous_end_utc
                )
                if has_prev
                else None
            )
            ch = await ReportsRepository.get_case_and_sla_charts(session, ctx)

            tot = cur["total_kasus"]
            done = cur["kasus_selesai"]
            sla_den = cur["kasus_ber_tenggat"]
            sla_ok = cur["kasus_patuh_sla"]
            res_rate = round((done / tot) * 100.0, 2) if tot > 0 else None
            sla_rate = round((sla_ok / sla_den) * 100.0, 2) if sla_den > 0 else None

            prev_res_rate = (
                round((prev["kasus_selesai"] / prev["total_kasus"]) * 100.0, 2)
                if (prev and prev["total_kasus"] > 0)
                else None
            )
            prev_sla_rate = (
                round((prev["kasus_patuh_sla"] / prev["kasus_ber_tenggat"]) * 100.0, 2)
                if (prev and prev["kasus_ber_tenggat"] > 0)
                else None
            )

            all_buckets = sorted(set(ch["opened_by_bucket"].keys()) | set(ch["closed_by_bucket"].keys()))
            open_close_trend = [
                {
                    "period": b,
                    "opened": ch["opened_by_bucket"].get(b, 0),
                    "closed": ch["closed_by_bucket"].get(b, 0),
                }
                for b in all_buckets
            ]
            pic_chart_data = [
                {
                    "label": r["pic_nama"],
                    "aktif": int(r["aktif"] or 0),
                    "selesai": int(r["selesai"] or 0),
                    "melewati_sla": int(r["melewati_sla"] or 0),
                    "total": int(r["total"] or 0),
                    "avg_resolution_days": (
                        round(float(r["avg_res_days"]), 2) if r["avg_res_days"] is not None else None
                    ),
                }
                for r in ch["pic_performance"]
            ]

            if ctx.report_type == ReportType.REKAP_KASUS:
                kpis = [
                    ReportKpiItem(
                        key="total_kasus",
                        label="Total Kasus",
                        value=float(tot),
                        unit="kasus",
                        formula="Seluruh aspirasi yang telah diteruskan menjadi kasus operasional",
                        numerator=tot,
                        denominator=tot,
                        comparison=_compare(float(tot), float(prev["total_kasus"]) if prev else None, ctx.previous_period_label),
                    ),
                    ReportKpiItem(
                        key="kasus_aktif",
                        label="Kasus Aktif",
                        value=float(cur["kasus_aktif"]),
                        unit="kasus",
                        formula="Kasus berstatus Ditinjau, Ditindaklanjuti, atau Menunggu Tanggapan",
                        numerator=cur["kasus_aktif"],
                        denominator=tot,
                        comparison=_compare(float(cur["kasus_aktif"]), float(prev["kasus_aktif"]) if prev else None, ctx.previous_period_label),
                    ),
                    ReportKpiItem(
                        key="kasus_selesai",
                        label="Kasus Selesai",
                        value=float(done),
                        unit="kasus",
                        formula="Kasus operasional yang telah selesai ditangani",
                        numerator=done,
                        denominator=tot,
                        comparison=_compare(float(done), float(prev["kasus_selesai"]) if prev else None, ctx.previous_period_label),
                    ),
                    ReportKpiItem(
                        key="kasus_melewati_sla",
                        label="Kasus Melewati SLA",
                        value=float(cur["kasus_melewati_sla"]),
                        unit="kasus",
                        formula="Kasus bertenggat yang melewati batas waktu penyelesaian SLA",
                        numerator=cur["kasus_melewati_sla"],
                        denominator=sla_den,
                        excluded_count=tot - sla_den,
                        comparison=_compare(float(cur["kasus_melewati_sla"]), float(prev["kasus_melewati_sla"]) if prev else None, ctx.previous_period_label),
                    ),
                    ReportKpiItem(
                        key="avg_response_hours",
                        label="Rata-rata Waktu Respons",
                        value=cur["avg_response_hours"],
                        display_text="Belum Tersedia" if cur["avg_response_hours"] is None else None,
                        unit="jam",
                        available=cur["avg_response_hours"] is not None,
                        formula="Rata-rata selisih waktu masuk hingga respons pertama kasus (jam)",
                        numerator=cur["kasus_terrespons"],
                        denominator=tot,
                        excluded_count=tot - cur["kasus_terrespons"],
                        comparison=_compare(cur["avg_response_hours"], prev["avg_response_hours"] if prev else None, ctx.previous_period_label),
                    ),
                    ReportKpiItem(
                        key="avg_resolution_days",
                        label="Rata-rata Waktu Penyelesaian",
                        value=cur["avg_resolution_days"],
                        display_text="Belum Tersedia" if cur["avg_resolution_days"] is None else None,
                        unit="hari",
                        available=cur["avg_resolution_days"] is not None,
                        formula="Rata-rata durasi sejak aspirasi masuk hingga kasus dinyatakan Selesai (hari)",
                        numerator=done,
                        denominator=tot,
                        excluded_count=tot - done,
                        comparison=_compare(cur["avg_resolution_days"], prev["avg_resolution_days"] if prev else None, ctx.previous_period_label),
                    ),
                ]
                charts = [
                    ReportChartItem(
                        key="case_status_distribution",
                        title="Distribusi Status Kasus",
                        type="bar",
                        description="Jumlah kasus operasional per status penanganan",
                        x_key="label",
                        series=[ReportChartSeries(key="total", label="Jumlah Kasus")],
                        data=ch["statuses"],
                    ),
                    ReportChartItem(
                        key="case_open_vs_close_trend",
                        title=f"Tren Pembukaan & Penyelesaian Kasus ({_GRANULARITY_LABELS.get(ch['granularity'], ch['granularity'])})",
                        type="line",
                        description="Perbandingan kasus dibuka dan diselesaikan pada rentang waktu terpilih",
                        x_key="period",
                        series=[
                            ReportChartSeries(key="opened", label="Kasus Dibuka"),
                            ReportChartSeries(key="closed", label="Kasus Selesai"),
                        ],
                        data=open_close_trend,
                    ),
                    ReportChartItem(
                        key="case_target_unit_distribution",
                        title="Distribusi Kasus per Unit Tujuan",
                        type="bar",
                        description="Sebaran unit/biro tujuan kasus",
                        x_key="label",
                        series=[ReportChartSeries(key="total", label="Jumlah Kasus")],
                        data=ch["target_units"],
                    ),
                    ReportChartItem(
                        key="pic_workload_distribution",
                        title="Beban Kasus per Penanggung Jawab",
                        type="bar",
                        description="Kasus aktif vs selesai berdasarkan PIC aktif",
                        x_key="label",
                        series=[
                            ReportChartSeries(key="aktif", label="Aktif"),
                            ReportChartSeries(key="selesai", label="Selesai"),
                        ],
                        data=pic_chart_data,
                    ),
                    ReportChartItem(
                        key="completion_ratio",
                        title="Perbandingan Kasus Selesai vs Aktif",
                        type="pie",
                        description="Proporsi penyelesaian kasus",
                        x_key="label",
                        series=[ReportChartSeries(key="total", label="Jumlah Kasus")],
                        data=[
                            {"label": "Selesai", "total": done},
                            {"label": "Belum Selesai (Aktif)", "total": cur["kasus_aktif"]},
                        ],
                    ),
                    ReportChartItem(
                        key="sla_compliance_distribution",
                        title="Status Kepatuhan SLA",
                        type="bar",
                        description="Sebaran kasus patuh, aktif dalam batas, melewati SLA, dan tanpa tenggat",
                        x_key="label",
                        series=[ReportChartSeries(key="total", label="Jumlah Kasus")],
                        data=[
                            {"label": "Sesuai SLA (Selesai)", "total": ch["sla_buckets"]["sesuai_sla_selesai"]},
                            {"label": "Dalam Batas (Aktif)", "total": ch["sla_buckets"]["aktif_dalam_batas"]},
                            {"label": "Melewati SLA", "total": ch["sla_buckets"]["melewati_sla"]},
                            {"label": "Tanpa Tenggat", "total": ch["sla_buckets"]["tanpa_tenggat"]},
                        ],
                    ),
                ]
                return CompiledReportAnalytics(
                    title=title, description=description, summary=cur, kpis=kpis, charts=charts, columns=columns
                )

            # C. Kinerja SLA
            kpis = [
                ReportKpiItem(
                    key="total_kasus_terukur",
                    label="Total Kasus Dasar Pengukuran",
                    value=float(tot),
                    unit="kasus",
                    formula="Seluruh kasus aktif dan selesai; kasus tanpa tenggat dikecualikan dari rasio kepatuhan SLA",
                    numerator=tot,
                    denominator=tot,
                    excluded_count=tot - sla_den,
                    comparison=_compare(float(tot), float(prev["total_kasus"]) if prev else None, ctx.previous_period_label),
                ),
                ReportKpiItem(
                    key="persentase_penyelesaian",
                    label="Persentase Penyelesaian",
                    value=res_rate,
                    display_text="Belum Tersedia" if res_rate is None else None,
                    unit="%",
                    available=res_rate is not None,
                    formula="Persentase kasus berstatus Selesai terhadap seluruh kasus periode terpilih",
                    numerator=done,
                    denominator=tot,
                    excluded_count=0,
                    comparison=_compare(res_rate, prev_res_rate, ctx.previous_period_label),
                ),
                ReportKpiItem(
                    key="avg_response_hours",
                    label="Rata-rata Waktu Respons",
                    value=cur["avg_response_hours"],
                    display_text="Belum Tersedia" if cur["avg_response_hours"] is None else None,
                    unit="jam",
                    available=cur["avg_response_hours"] is not None,
                    formula="Rata-rata selisih waktu masuk hingga respons pertama kasus (jam)",
                    numerator=cur["kasus_terrespons"],
                    denominator=tot,
                    excluded_count=tot - cur["kasus_terrespons"],
                    comparison=_compare(cur["avg_response_hours"], prev["avg_response_hours"] if prev else None, ctx.previous_period_label),
                ),
                ReportKpiItem(
                    key="avg_resolution_days",
                    label="Rata-rata Waktu Penyelesaian",
                    value=cur["avg_resolution_days"],
                    display_text="Belum Tersedia" if cur["avg_resolution_days"] is None else None,
                    unit="hari",
                    available=cur["avg_resolution_days"] is not None,
                    formula="Rata-rata lama penanganan kasus selesai sejak tanggal masuk (hari)",
                    numerator=done,
                    denominator=tot,
                    excluded_count=tot - done,
                    comparison=_compare(cur["avg_resolution_days"], prev["avg_resolution_days"] if prev else None, ctx.previous_period_label),
                ),
                ReportKpiItem(
                    key="jumlah_melewati_sla",
                    label="Jumlah Kasus Melewati SLA",
                    value=float(cur["kasus_melewati_sla"]),
                    unit="kasus",
                    formula="Kasus bertenggat yang melewati batas waktu penyelesaian atau selesai melebihi tenggat",
                    numerator=cur["kasus_melewati_sla"],
                    denominator=sla_den,
                    excluded_count=tot - sla_den,
                    comparison=_compare(float(cur["kasus_melewati_sla"]), float(prev["kasus_melewati_sla"]) if prev else None, ctx.previous_period_label),
                ),
                ReportKpiItem(
                    key="persentase_kepatuhan_sla",
                    label="Persentase Kepatuhan SLA",
                    value=sla_rate,
                    display_text="Belum Tersedia" if sla_rate is None else None,
                    unit="%",
                    available=sla_rate is not None,
                    formula="Persentase kasus bertenggat yang sesuai atau berada dalam batas SLA",
                    numerator=sla_ok,
                    denominator=sla_den,
                    excluded_count=tot - sla_den,
                    comparison=_compare(sla_rate, prev_sla_rate, ctx.previous_period_label),
                ),
            ]
            sla_trend_data = []
            res_trend_data = []
            for r in ch["sla_trend"]:
                den = int(r["ber_tenggat"] or 0)
                ok = int(r["patuh_sla"] or 0)
                rate = round((ok / den) * 100.0, 2) if den > 0 else None
                sla_trend_data.append({"period": str(r["bucket"]), "compliance_percent": rate, "breached": int(r["melewati_sla"] or 0)})
                res_trend_data.append(
                    {
                        "period": str(r["bucket"]),
                        "avg_resolution_days": round(float(r["avg_res_days"]), 2) if r["avg_res_days"] is not None else None,
                    }
                )
            charts = [
                ReportChartItem(
                    key="sla_compliance_trend",
                    title=f"Tren Kepatuhan SLA ({_GRANULARITY_LABELS.get(ch['granularity'], ch['granularity'])})",
                    type="line",
                    description="Persentase kepatuhan SLA dan jumlah keterlambatan per periode",
                    x_key="period",
                    series=[
                        ReportChartSeries(key="compliance_percent", label="Kepatuhan SLA (%)"),
                        ReportChartSeries(key="breached", label="Melewati SLA"),
                    ],
                    data=sla_trend_data,
                ),
                ReportChartItem(
                    key="avg_resolution_trend",
                    title=f"Tren Rata-rata Waktu Penyelesaian ({_GRANULARITY_LABELS.get(ch['granularity'], ch['granularity'])})",
                    type="line",
                    description="Rata-rata durasi penyelesaian kasus selesai (hari)",
                    x_key="period",
                    series=[ReportChartSeries(key="avg_resolution_days", label="Rata-rata (Hari)")],
                    data=res_trend_data,
                ),
                ReportChartItem(
                    key="sla_vs_breach_comparison",
                    title="Perbandingan Kasus Patuh vs Melewati SLA",
                    type="pie",
                    description="Kasus memiliki tenggat SLA yang patuh vs melanggar",
                    x_key="label",
                    series=[ReportChartSeries(key="total", label="Jumlah Kasus")],
                    data=[
                        {"label": "Patuh SLA (Selesai/Dalam Batas)", "total": sla_ok},
                        {"label": "Melewati SLA", "total": cur["kasus_melewati_sla"]},
                    ],
                ),
                ReportChartItem(
                    key="resolution_duration_buckets",
                    title="Distribusi Waktu Penyelesaian",
                    type="bar",
                    description="Pengelompokan durasi penyelesaian kasus",
                    x_key="label",
                    series=[ReportChartSeries(key="total", label="Jumlah Kasus")],
                    data=[
                        {"label": "<= 24 Jam", "total": ch["duration_distribution"]["under_24h"]},
                        {"label": "1-3 Hari", "total": ch["duration_distribution"]["days_1_3"]},
                        {"label": "3-7 Hari", "total": ch["duration_distribution"]["days_3_7"]},
                        {"label": "> 7 Hari", "total": ch["duration_distribution"]["over_7_days"]},
                        {"label": "Belum Selesai", "total": ch["duration_distribution"]["belum_selesai"]},
                    ],
                ),
                ReportChartItem(
                    key="performance_by_category",
                    title="Kinerja Berdasarkan Kategori",
                    type="bar",
                    description="Total, selesai, dan pelanggaran SLA per kategori",
                    x_key="label",
                    series=[
                        ReportChartSeries(key="selesai", label="Selesai"),
                        ReportChartSeries(key="melewati_sla", label="Melewati SLA"),
                    ],
                    data=[
                        {
                            "label": str(r["label"]),
                            "total": int(r["total"] or 0),
                            "selesai": int(r["selesai"] or 0),
                            "melewati_sla": int(r["melewati_sla"] or 0),
                            "avg_resolution_days": round(float(r["avg_res_days"]), 2) if r["avg_res_days"] is not None else None,
                        }
                        for r in ch["category_performance"]
                    ],
                ),
                ReportChartItem(
                    key="performance_by_pic",
                    title="Kinerja Berdasarkan Penanggung Jawab Aktif",
                    type="bar",
                    description="Penyelesaian dan kepatuhan SLA per PIC aktif (non-ranked)",
                    x_key="label",
                    series=[
                        ReportChartSeries(key="selesai", label="Selesai"),
                        ReportChartSeries(key="melewati_sla", label="Melewati SLA"),
                    ],
                    data=pic_chart_data,
                ),
            ]
            summary = {**cur, "persentase_penyelesaian": res_rate, "persentase_kepatuhan_sla": sla_rate}
            return CompiledReportAnalytics(
                title=title, description=description, summary=summary, kpis=kpis, charts=charts, columns=columns
            )

        if ctx.report_type == ReportType.PEMETAAN_ISU:
            cur = await ReportsRepository.get_pemetaan_isu_metrics(
                session, ctx, start_utc=ctx.period_start_utc, end_utc=ctx.period_end_utc
            )
            prev = (
                await ReportsRepository.get_pemetaan_isu_metrics(
                    session, ctx, start_utc=ctx.previous_start_utc, end_utc=ctx.previous_end_utc
                )
                if has_prev
                else None
            )
            ch = await ReportsRepository.get_pemetaan_isu_charts(session, ctx)
            rec_map = ch["recommendations_by_category"]
            kpis = [
                ReportKpiItem(
                    key="total_isu_dianalisis",
                    label="Total Isu Dianalisis",
                    value=float(cur["total_isu"]),
                    unit="aspirasi",
                    formula="Seluruh aspirasi aktif pada klaster pemetaan isu di periode terpilih",
                    numerator=cur["total_isu"],
                    denominator=cur["total_isu"],
                    comparison=_compare(float(cur["total_isu"]), float(prev["total_isu"]) if prev else None, ctx.previous_period_label),
                ),
                ReportKpiItem(
                    key="kategori_isu_dominan",
                    label="Kategori Isu Dominan",
                    value=float(cur["dominant_category_count"]),
                    display_text=cur["dominant_category_name"] or "Belum Tersedia",
                    unit="aspirasi",
                    available=cur["dominant_category_name"] is not None,
                    formula="Kategori dengan jumlah aspirasi terbanyak pada periode terpilih",
                    numerator=cur["dominant_category_count"],
                    denominator=cur["total_isu"],
                ),
                ReportKpiItem(
                    key="unit_tujuan_tersering",
                    label="Unit Tujuan Tersering",
                    value=float(cur["dominant_unit_count"]),
                    display_text=cur["dominant_unit_name"] or "Belum Tersedia",
                    unit="aspirasi",
                    available=cur["dominant_unit_name"] is not None,
                    formula="Unit atau biro yang paling sering menerima aspirasi mahasiswa",
                    numerator=cur["dominant_unit_count"],
                    denominator=cur["total_isu"],
                ),
                ReportKpiItem(
                    key="isu_urgensi_tinggi_kritis",
                    label="Isu Urgensi Tinggi & Kritis",
                    value=float(cur["tinggi_kritis"]),
                    unit="aspirasi",
                    formula="Aspirasi dengan tingkat urgensi Tinggi atau Kritis",
                    numerator=cur["tinggi_kritis"],
                    denominator=cur["total_isu"],
                    comparison=_compare(float(cur["tinggi_kritis"]), float(prev["tinggi_kritis"]) if prev else None, ctx.previous_period_label),
                ),
                ReportKpiItem(
                    key="total_rekomendasi_isu",
                    label="Rekomendasi Isu Dibuat",
                    value=float(cur["total_rekomendasi"]),
                    unit="rekomendasi",
                    formula="Jumlah rekomendasi kebijakan aktif pada Bank Isu Komisi I",
                    numerator=cur["total_rekomendasi"],
                    denominator=cur["total_rekomendasi"],
                    comparison=_compare(float(cur["total_rekomendasi"]), float(prev["total_rekomendasi"]) if prev else None, ctx.previous_period_label),
                ),
            ]
            charts = [
                ReportChartItem(
                    key="issue_by_category",
                    title="Distribusi Isu per Kategori",
                    type="bar",
                    description="Agregasi isu berdasarkan kategori tanpa identitas pelapor",
                    x_key="label",
                    series=[ReportChartSeries(key="total", label="Jumlah Isu")],
                    data=[{"label": str(r["label"]), "total": int(r["total"] or 0)} for r in ch["categories"]],
                ),
                ReportChartItem(
                    key="issue_by_urgency",
                    title="Distribusi Isu per Urgensi",
                    type="bar",
                    description="Jumlah isu menurut tingkat urgensi",
                    x_key="label",
                    series=[ReportChartSeries(key="total", label="Jumlah Isu")],
                    data=ch["urgencies"],
                ),
                ReportChartItem(
                    key="issue_by_target_unit",
                    title="Distribusi Isu per Unit Tujuan",
                    type="bar",
                    description="Jumlah isu menurut biro atau unit tujuan",
                    x_key="label",
                    series=[ReportChartSeries(key="total", label="Jumlah Isu")],
                    data=ch["target_units"],
                ),
                ReportChartItem(
                    key="issue_by_faculty_or_location",
                    title="Distribusi Fakultas / Lokasi",
                    type="bar",
                    description="Agregasi asal fakultas atau lokasi tanpa identitas mahasiswa",
                    x_key="label",
                    series=[ReportChartSeries(key="total", label="Jumlah Isu")],
                    data=ch["faculties_or_locations"],
                ),
                ReportChartItem(
                    key="issue_trend",
                    title=f"Tren Kemunculan Isu ({_GRANULARITY_LABELS.get(ch['granularity'], ch['granularity'])})",
                    type="line",
                    description="Tren isu mahasiswa pada rentang waktu terpilih",
                    x_key="period",
                    series=[ReportChartSeries(key="total", label="Jumlah Isu")],
                    data=ch["trend"],
                ),
                ReportChartItem(
                    key="issue_vs_recommendation",
                    title="Perbandingan Isu vs Rekomendasi Strategis",
                    type="bar",
                    description="Jumlah aspirasi vs rekomendasi kebijakan per kategori",
                    x_key="label",
                    series=[
                        ReportChartSeries(key="issues", label="Jumlah Isu"),
                        ReportChartSeries(key="recommendations", label="Rekomendasi"),
                    ],
                    data=[
                        {
                            "label": str(r["label"]),
                            "issues": int(r["total"] or 0),
                            "recommendations": rec_map.get(str(r["label"]), 0),
                        }
                        for r in ch["categories"]
                    ],
                ),
            ]
            return CompiledReportAnalytics(
                title=title, description=description, summary=cur, kpis=kpis, charts=charts, columns=columns
            )

        # E. Aktivitas Advokasi
        cur = await ReportsRepository.get_aktivitas_advokasi_metrics(
            session, ctx, start_utc=ctx.period_start_utc, end_utc=ctx.period_end_utc
        )
        prev = (
            await ReportsRepository.get_aktivitas_advokasi_metrics(
                session, ctx, start_utc=ctx.previous_start_utc, end_utc=ctx.previous_end_utc
            )
            if has_prev
            else None
        )
        ch = await ReportsRepository.get_aktivitas_advokasi_charts(session, ctx)
        adv_buckets = sorted(set(ch["audiensi_by_bucket"].keys()) | set(ch["agenda_by_bucket"].keys()))
        adv_trend_data = [
            {
                "period": b,
                "audiensi": ch["audiensi_by_bucket"].get(b, 0),
                "agenda": ch["agenda_by_bucket"].get(b, 0),
                "total": ch["audiensi_by_bucket"].get(b, 0) + ch["agenda_by_bucket"].get(b, 0),
            }
            for b in adv_buckets
        ]
        kpis = [
            ReportKpiItem(
                key="total_audiensi",
                label="Jumlah Audiensi",
                value=float(cur["total_audiensi"]),
                unit="kegiatan",
                formula="Seluruh kegiatan audiensi kampus pada periode terpilih",
                numerator=cur["total_audiensi"],
                denominator=cur["total_aktivitas"],
                comparison=_compare(float(cur["total_audiensi"]), float(prev["total_audiensi"]) if prev else None, ctx.previous_period_label),
            ),
            ReportKpiItem(
                key="audiensi_terlaksana",
                label="Audiensi Terlaksana",
                value=float(cur["audiensi_terlaksana"]),
                unit="kegiatan",
                formula="Kegiatan audiensi kampus yang sudah selesai dilaksanakan",
                numerator=cur["audiensi_terlaksana"],
                denominator=cur["total_audiensi"],
                comparison=_compare(float(cur["audiensi_terlaksana"]), float(prev["audiensi_terlaksana"]) if prev else None, ctx.previous_period_label),
            ),
            ReportKpiItem(
                key="audiensi_terjadwal",
                label="Audiensi Terjadwal",
                value=float(cur["audiensi_terjadwal"]),
                unit="kegiatan",
                formula="Kegiatan audiensi yang telah dijadwalkan untuk dilaksanakan",
                numerator=cur["audiensi_terjadwal"],
                denominator=cur["total_audiensi"],
                comparison=_compare(float(cur["audiensi_terjadwal"]), float(prev["audiensi_terjadwal"]) if prev else None, ctx.previous_period_label),
            ),
            ReportKpiItem(
                key="audiensi_menunggu_tl",
                label="Audiensi Menunggu Tindak Lanjut",
                value=float(cur["audiensi_menunggu_tl"]),
                unit="kegiatan",
                formula="Audiensi yang masih menunggu langkah tindak lanjut lanjutan",
                numerator=cur["audiensi_menunggu_tl"],
                denominator=cur["total_audiensi"],
                comparison=_compare(float(cur["audiensi_menunggu_tl"]), float(prev["audiensi_menunggu_tl"]) if prev else None, ctx.previous_period_label),
            ),
            ReportKpiItem(
                key="total_agenda_parlemen",
                label="Jumlah Agenda Parlemen",
                value=float(cur["total_agenda_parlemen"]),
                unit="agenda",
                formula="Seluruh agenda rapat atau sidang kelembagaan Komisi I pada periode terpilih",
                numerator=cur["total_agenda_parlemen"],
                denominator=cur["total_aktivitas"],
                comparison=_compare(float(cur["total_agenda_parlemen"]), float(prev["total_agenda_parlemen"]) if prev else None, ctx.previous_period_label),
            ),
            ReportKpiItem(
                key="total_aktivitas_advokasi",
                label="Total Aktivitas Advokasi",
                value=float(cur["total_aktivitas"]),
                unit="aktivitas",
                formula="Gabungan seluruh kegiatan audiensi kampus dan agenda kelembagaan",
                numerator=cur["total_aktivitas"],
                denominator=cur["total_aktivitas"],
                comparison=_compare(float(cur["total_aktivitas"]), float(prev["total_aktivitas"]) if prev else None, ctx.previous_period_label),
            ),
        ]
        charts = [
            ReportChartItem(
                key="advocacy_activity_trend",
                title=f"Tren Aktivitas Advokasi ({_GRANULARITY_LABELS.get(ch['granularity'], ch['granularity'])})",
                type="line",
                description="Tren jumlah audiensi dan agenda parlemen",
                x_key="period",
                series=[
                    ReportChartSeries(key="audiensi", label="Audiensi"),
                    ReportChartSeries(key="agenda", label="Agenda Parlemen"),
                    ReportChartSeries(key="total", label="Total Aktivitas"),
                ],
                data=adv_trend_data,
            ),
            ReportChartItem(
                key="audience_status_distribution",
                title="Distribusi Status Audiensi",
                type="bar",
                description="Sebaran status audiensi kampus",
                x_key="label",
                series=[ReportChartSeries(key="total", label="Jumlah")],
                data=ch["audience_statuses"],
            ),
            ReportChartItem(
                key="agenda_type_distribution",
                title="Distribusi Jenis Agenda Parlemen",
                type="bar",
                description="Sebaran agenda berdasarkan jenis rapat/kegiatan",
                x_key="label",
                series=[ReportChartSeries(key="total", label="Jumlah")],
                data=ch["agenda_types"],
            ),
            ReportChartItem(
                key="activity_by_period",
                title="Aktivitas Berdasarkan Periode",
                type="bar",
                description="Total aktivitas gabungan per interval waktu",
                x_key="period",
                series=[ReportChartSeries(key="total", label="Total Aktivitas")],
                data=[{"period": d["period"], "total": d["total"]} for d in adv_trend_data],
            ),
            ReportChartItem(
                key="audience_vs_agenda_comparison",
                title="Perbandingan Audiensi vs Agenda",
                type="pie",
                description="Proporsi audiensi kampus dibanding agenda parlemen",
                x_key="label",
                series=[ReportChartSeries(key="total", label="Jumlah")],
                data=[
                    {"label": "Audiensi Kampus", "total": cur["total_audiensi"]},
                    {"label": "Agenda Parlemen", "total": cur["total_agenda_parlemen"]},
                ],
            ),
        ]
        return CompiledReportAnalytics(
            title=title, description=description, summary=cur, kpis=kpis, charts=charts, columns=columns
        )
