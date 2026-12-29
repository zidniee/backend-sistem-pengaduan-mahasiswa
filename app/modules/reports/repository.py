"""SQLAlchemy Async repository queries and batched fetches for Reporting & Analytics."""

from datetime import datetime, timezone
from typing import Any, AsyncIterator, Dict, List, Optional, Tuple

from sqlalchemy import (
    String,
    and_,
    case,
    cast,
    func,
    literal,
    or_,
    select,
    text,
    union_all,
)
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.modules.advocacy.models import (
    AgendaParlemen,
    Audiensi,
    AudiensiAspirasi,
    FormatEkspor,
    ModePrivasiEkspor,
    RekomendasiIsu,
    RiwayatEkspor,
    StatusAgendaParlemen,
    StatusAudiensi,
    StatusEkspor,
    StatusRekomendasiIsu,
)
from app.modules.aspirations.models import (
    Aspirasi,
    Kategori,
    StatusAspirasi,
    StatusVerifikasi,
    UrgensiAspirasi,
)
from app.modules.classification.models import (
    PrediksiML,
    StatusInferensiML,
    StatusValidasiML,
)
from app.modules.master.models import Fakultas, LokasiKejadian, UnitTujuan
from app.modules.master.query_helpers import (
    TargetUnitFilterSpec,
    build_target_unit_condition,
    build_target_unit_grouping,
)
from app.modules.reports.schemas import (
    ActivityTypeFilter,
    ReportType,
    ResolvedReportContext,
    SlaStatusFilter,
)
from app.modules.users.models import Pengguna
from app.modules.workflow.transitions import ACTIVE_CASE_STATUSES


def naive_utc(dt: datetime) -> datetime:
    """Normalize timezone-aware datetimes to naive UTC for MySQL DATETIME comparisons."""
    if dt.tzinfo is None:
        return dt
    return dt.astimezone(timezone.utc).replace(tzinfo=None)


def resolve_trend_granularity(ctx: ResolvedReportContext) -> str:
    """Pick UTC bucket granularity (`day`, `week`, or `month`) based on effective span."""
    if ctx.period_start_utc is not None and ctx.period_end_utc is not None:
        days = (ctx.period_end_utc - ctx.period_start_utc).days + 1
        if days <= 45:
            return "day"
        if days <= 185:
            return "week"
    return "month"


def _mysql_bucket_expr(col: Any, granularity: str) -> Any:
    if granularity == "day":
        return func.date_format(col, "%Y-%m-%d")
    if granularity == "week":
        return func.date_format(col, "%x-W%v")
    return func.date_format(col, "%Y-%m")


class ReportsRepository:
    """SQL aggregation and batched projection repository shared by preview & exporters."""

    @staticmethod
    def _case_identity_conditions() -> Tuple[Any, ...]:
        return (
            Aspirasi.status_verifikasi == StatusVerifikasi.DITERUSKAN_KASUS,
            Aspirasi.nomor_kasus.is_not(None),
        )

    @staticmethod
    def _is_case_expr() -> Any:
        return and_(
            Aspirasi.status_verifikasi == StatusVerifikasi.DITERUSKAN_KASUS,
            Aspirasi.nomor_kasus.is_not(None),
        )

    @staticmethod
    def _sla_breach_expr(current_utc: datetime) -> Any:
        return and_(
            Aspirasi.tenggat_sla.is_not(None),
            or_(
                and_(
                    Aspirasi.status != StatusAspirasi.SELESAI,
                    Aspirasi.tenggat_sla < current_utc,
                ),
                and_(
                    Aspirasi.status == StatusAspirasi.SELESAI,
                    Aspirasi.selesai_pada.is_not(None),
                    Aspirasi.selesai_pada > Aspirasi.tenggat_sla,
                ),
            ),
        )

    @staticmethod
    def _unit_spec(ctx: ResolvedReportContext) -> Optional[TargetUnitFilterSpec]:
        if ctx.unit_tujuan is None:
            return None
        names = ctx.unit_tujuan_match_names or (ctx.unit_tujuan.strip().lower(),)
        return TargetUnitFilterSpec(
            unit_tujuan_id=ctx.unit_tujuan_id,
            label=ctx.unit_tujuan,
            match_names=names,
        )

    @classmethod
    def _aspirasi_conditions(
        cls,
        ctx: ResolvedReportContext,
        *,
        start_utc: Optional[datetime],
        end_utc: Optional[datetime],
        cases_only: bool = False,
        apply_date_on: Any = None,
    ) -> list[Any]:
        date_col = apply_date_on if apply_date_on is not None else Aspirasi.created_at
        conditions: list[Any] = [Aspirasi.deleted_at.is_(None)]
        if cases_only:
            conditions.extend(cls._case_identity_conditions())

        if start_utc is not None:
            conditions.append(date_col >= naive_utc(start_utc))
        if end_utc is not None:
            conditions.append(date_col <= naive_utc(end_utc))
        if ctx.kategori_id is not None:
            conditions.append(Aspirasi.kategori_id == ctx.kategori_id)
        if ctx.urgensi is not None:
            conditions.append(Aspirasi.urgensi == UrgensiAspirasi(ctx.urgensi))
        unit_spec = cls._unit_spec(ctx)
        if unit_spec is not None:
            unit_cond = build_target_unit_condition(
                Aspirasi.unit_tujuan_id,
                Aspirasi.unit_tujuan,
                unit_spec,
            )
            if unit_cond is not None:
                conditions.append(unit_cond)
        if ctx.status is not None:
            conditions.append(Aspirasi.status == StatusAspirasi(ctx.status))
        if ctx.status_verifikasi is not None:
            conditions.append(
                Aspirasi.status_verifikasi == StatusVerifikasi(ctx.status_verifikasi)
            )
        if ctx.fakultas_id is not None:
            conditions.append(Aspirasi.fakultas_id == ctx.fakultas_id)
        if ctx.lokasi_id is not None:
            conditions.append(Aspirasi.lokasi_id == ctx.lokasi_id)
        if ctx.penanggung_jawab_id is not None:
            conditions.append(Aspirasi.penanggung_jawab_id == ctx.penanggung_jawab_id)

        if ctx.sla_status is not None:
            now_naive = naive_utc(ctx.generated_at_utc)
            breach = cls._sla_breach_expr(now_naive)
            if ctx.sla_status == SlaStatusFilter.MELEWATI_SLA:
                conditions.append(breach)
            elif ctx.sla_status == SlaStatusFilter.DALAM_BATAS:
                conditions.append(
                    and_(
                        Aspirasi.tenggat_sla.is_not(None),
                        Aspirasi.status != StatusAspirasi.SELESAI,
                        Aspirasi.tenggat_sla >= now_naive,
                    )
                )
            elif ctx.sla_status == SlaStatusFilter.SESUAI_SLA:
                conditions.append(
                    and_(
                        Aspirasi.tenggat_sla.is_not(None),
                        ~breach,
                    )
                )
        return conditions

    @staticmethod
    def _latest_ml_subquery():
        """Subquery selecting latest non-deleted PrediksiML id per aspirasi_id (1:0..1)."""
        return (
            select(
                PrediksiML.aspirasi_id.label("ml_aspirasi_id"),
                func.max(PrediksiML.id).label("max_ml_id"),
            )
            .where(PrediksiML.deleted_at.is_(None))
            .group_by(PrediksiML.aspirasi_id)
            .subquery("latest_ml_map")
        )

    # -----------------------------------------------------------------------
    # A. Rekap Aspirasi Queries
    # -----------------------------------------------------------------------

    @classmethod
    async def get_rekap_aspirasi_metrics(
        cls,
        session: AsyncSession,
        ctx: ResolvedReportContext,
        *,
        start_utc: Optional[datetime],
        end_utc: Optional[datetime],
    ) -> Dict[str, int]:
        conds = cls._aspirasi_conditions(ctx, start_utc=start_utc, end_utc=end_utc)
        is_case = cls._is_case_expr()
        stmt = select(
            func.count(Aspirasi.id).label("total_aspirasi"),
            func.coalesce(
                func.sum(
                    case(
                        (
                            Aspirasi.status_verifikasi.in_(
                                (StatusVerifikasi.DITERIMA, StatusVerifikasi.DITERUSKAN_KASUS)
                            ),
                            1,
                        ),
                        else_=0,
                    )
                ),
                0,
            ).label("aspirasi_terverifikasi"),
            func.coalesce(func.sum(case((is_case, 1), else_=0)), 0).label(
                "aspirasi_diteruskan_kasus"
            ),
            func.coalesce(
                func.sum(
                    case(
                        (
                            Aspirasi.status_verifikasi.in_(
                                (
                                    StatusVerifikasi.MENUNGGU_VERIFIKASI,
                                    StatusVerifikasi.BUTUH_INFO,
                                )
                            ),
                            1,
                        ),
                        else_=0,
                    )
                ),
                0,
            ).label("aspirasi_belum_diverifikasi"),
            func.coalesce(
                func.sum(
                    case((Aspirasi.status_verifikasi == StatusVerifikasi.DITOLAK, 1), else_=0)
                ),
                0,
            ).label("aspirasi_ditolak"),
        ).where(*conds)
        row = (await session.execute(stmt)).mappings().one()
        return {k: int(v or 0) for k, v in row.items()}

    @classmethod
    async def get_rekap_aspirasi_charts(
        cls,
        session: AsyncSession,
        ctx: ResolvedReportContext,
    ) -> Dict[str, Any]:
        conds = cls._aspirasi_conditions(
            ctx,
            start_utc=ctx.period_start_utc,
            end_utc=ctx.period_end_utc,
        )
        granularity = resolve_trend_granularity(ctx)
        bucket_expr = _mysql_bucket_expr(Aspirasi.created_at, granularity)

        trend_rows = (
            await session.execute(
                select(bucket_expr.label("bucket"), func.count(Aspirasi.id).label("total"))
                .where(*conds)
                .group_by(bucket_expr)
                .order_by(bucket_expr.asc())
            )
        ).mappings().all()

        cat_rows = (
            await session.execute(
                select(
                    func.coalesce(Kategori.nama, "Belum Dikategorikan").label("label"),
                    func.count(Aspirasi.id).label("total"),
                )
                .select_from(Aspirasi)
                .outerjoin(Kategori, Aspirasi.kategori_id == Kategori.id)
                .where(*conds)
                .group_by(Aspirasi.kategori_id, Kategori.nama)
                .order_by(func.count(Aspirasi.id).desc(), Kategori.nama.asc())
            )
        ).mappings().all()

        urg_rows = (
            await session.execute(
                select(Aspirasi.urgensi.label("urgensi"), func.count(Aspirasi.id).label("total"))
                .where(*conds)
                .group_by(Aspirasi.urgensi)
            )
        ).mappings().all()

        verif_rows = (
            await session.execute(
                select(
                    Aspirasi.status_verifikasi.label("status_verifikasi"),
                    func.count(Aspirasi.id).label("total"),
                )
                .where(*conds)
                .group_by(Aspirasi.status_verifikasi)
            )
        ).mappings().all()

        unit_label, unit_group_cols = build_target_unit_grouping(
            Aspirasi.unit_tujuan_id,
            Aspirasi.unit_tujuan,
        )
        unit_rows = (
            await session.execute(
                select(unit_label.label("label"), func.count(Aspirasi.id).label("total"))
                .select_from(Aspirasi)
                .outerjoin(UnitTujuan, Aspirasi.unit_tujuan_id == UnitTujuan.id)
                .where(*conds)
                .group_by(*unit_group_cols)
                .order_by(func.count(Aspirasi.id).desc(), unit_label.asc())
            )
        ).mappings().all()

        latest_ml_map = cls._latest_ml_subquery()
        ml_stmt = (
            select(
                func.count(PrediksiML.id).label("total_prediksi"),
                func.coalesce(
                    func.sum(
                        case((PrediksiML.status_inferensi == StatusInferensiML.BERHASIL, 1), else_=0)
                    ),
                    0,
                ).label("inferensi_berhasil"),
                func.coalesce(
                    func.sum(
                        case((PrediksiML.status_inferensi == StatusInferensiML.GAGAL, 1), else_=0)
                    ),
                    0,
                ).label("inferensi_gagal"),
                func.coalesce(
                    func.sum(
                        case((PrediksiML.status_validasi == StatusValidasiML.PENDING, 1), else_=0)
                    ),
                    0,
                ).label("pending"),
                func.coalesce(
                    func.sum(
                        case((PrediksiML.status_validasi == StatusValidasiML.APPROVED, 1), else_=0)
                    ),
                    0,
                ).label("approved"),
                func.coalesce(
                    func.sum(
                        case((PrediksiML.status_validasi == StatusValidasiML.CORRECTED, 1), else_=0)
                    ),
                    0,
                ).label("corrected"),
            )
            .select_from(Aspirasi)
            .join(latest_ml_map, Aspirasi.id == latest_ml_map.c.ml_aspirasi_id)
            .join(PrediksiML, PrediksiML.id == latest_ml_map.c.max_ml_id)
            .where(*conds)
        )
        ml_row = dict((await session.execute(ml_stmt)).mappings().one())
        return {
            "granularity": granularity,
            "trend": [
                {"period": str(r["bucket"]), "total": int(r["total"] or 0)}
                for r in trend_rows
                if r["bucket"] is not None
            ],
            "categories": [
                {"label": str(r["label"]), "total": int(r["total"] or 0)} for r in cat_rows
            ],
            "urgencies": [
                {
                    "label": r["urgensi"].value if hasattr(r["urgensi"], "value") else str(r["urgensi"]),
                    "total": int(r["total"] or 0),
                }
                for r in urg_rows
            ],
            "verification_statuses": [
                {
                    "label": (
                        r["status_verifikasi"].value
                        if hasattr(r["status_verifikasi"], "value")
                        else str(r["status_verifikasi"])
                    ),
                    "total": int(r["total"] or 0),
                }
                for r in verif_rows
            ],
            "target_units": [
                {"label": str(r["label"]), "total": int(r["total"] or 0)} for r in unit_rows
            ],
            "ml_summary": {k: int(v or 0) for k, v in ml_row.items()},
        }

    @classmethod
    def _build_rekap_aspirasi_row_stmt(cls, ctx: ResolvedReportContext):
        conds = cls._aspirasi_conditions(
            ctx,
            start_utc=ctx.period_start_utc,
            end_utc=ctx.period_end_utc,
        )
        latest_ml_map = cls._latest_ml_subquery()
        return (
            select(
                Aspirasi.id.label("id"),
                Aspirasi.kode_pelacakan.label("kode_pelacakan"),
                Aspirasi.created_at.label("created_at"),
                Aspirasi.judul.label("judul"),
                Kategori.nama.label("kategori_nama"),
                Aspirasi.urgensi.label("urgensi"),
                Aspirasi.unit_tujuan.label("unit_tujuan"),
                Aspirasi.status_verifikasi.label("status_verifikasi"),
                Aspirasi.status.label("status"),
                Aspirasi.mode_identitas.label("mode_identitas"),
                Aspirasi.is_rahasia.label("is_rahasia"),
                Aspirasi.nama_pelapor.label("nama_pelapor"),
                Aspirasi.nim_pelapor.label("nim_pelapor"),
                PrediksiML.status_inferensi.label("ml_status_inferensi"),
                PrediksiML.status_validasi.label("ml_status_validasi"),
                PrediksiML.prediksi_urgensi.label("ml_urgensi"),
                PrediksiML.prediksi_unit_tujuan.label("ml_unit_tujuan"),
            )
            .select_from(Aspirasi)
            .outerjoin(Kategori, Aspirasi.kategori_id == Kategori.id)
            .outerjoin(latest_ml_map, Aspirasi.id == latest_ml_map.c.ml_aspirasi_id)
            .outerjoin(PrediksiML, PrediksiML.id == latest_ml_map.c.max_ml_id)
            .where(*conds)
            .order_by(Aspirasi.created_at.desc(), Aspirasi.id.desc())
        )

    # -----------------------------------------------------------------------
    # B & C. Rekap Kasus & Kinerja SLA Queries
    # -----------------------------------------------------------------------

    @classmethod
    async def get_case_metrics(
        cls,
        session: AsyncSession,
        ctx: ResolvedReportContext,
        *,
        start_utc: Optional[datetime],
        end_utc: Optional[datetime],
    ) -> Dict[str, Any]:
        conds = cls._aspirasi_conditions(
            ctx,
            start_utc=start_utc,
            end_utc=end_utc,
            cases_only=True,
        )
        now_naive = naive_utc(ctx.generated_at_utc)
        breach = cls._sla_breach_expr(now_naive)

        stmt = select(
            func.count(Aspirasi.id).label("total_kasus"),
            func.coalesce(
                func.sum(case((Aspirasi.status.in_(ACTIVE_CASE_STATUSES), 1), else_=0)),
                0,
            ).label("kasus_aktif"),
            func.coalesce(
                func.sum(case((Aspirasi.status == StatusAspirasi.SELESAI, 1), else_=0)),
                0,
            ).label("kasus_selesai"),
            func.coalesce(func.sum(case((breach, 1), else_=0)), 0).label("kasus_melewati_sla"),
            func.coalesce(
                func.sum(case((Aspirasi.tenggat_sla.is_not(None), 1), else_=0)),
                0,
            ).label("kasus_ber_tenggat"),
            func.coalesce(
                func.sum(case((and_(Aspirasi.tenggat_sla.is_not(None), ~breach), 1), else_=0)),
                0,
            ).label("kasus_patuh_sla"),
            func.coalesce(
                func.sum(case((Aspirasi.direspons_pertama_pada.is_not(None), 1), else_=0)),
                0,
            ).label("kasus_terrespons"),
            func.avg(
                case(
                    (
                        Aspirasi.direspons_pertama_pada.is_not(None),
                        func.timestampdiff(
                            text("MINUTE"),
                            Aspirasi.created_at,
                            Aspirasi.direspons_pertama_pada,
                        )
                        / 60.0,
                    ),
                    else_=None,
                )
            ).label("avg_response_hours"),
            func.avg(
                case(
                    (
                        and_(
                            Aspirasi.status == StatusAspirasi.SELESAI,
                            Aspirasi.selesai_pada.is_not(None),
                        ),
                        func.timestampdiff(
                            text("HOUR"),
                            Aspirasi.created_at,
                            Aspirasi.selesai_pada,
                        )
                        / 24.0,
                    ),
                    else_=None,
                )
            ).label("avg_resolution_days"),
        ).where(*conds)

        row = dict((await session.execute(stmt)).mappings().one())
        return {
            "total_kasus": int(row["total_kasus"] or 0),
            "kasus_aktif": int(row["kasus_aktif"] or 0),
            "kasus_selesai": int(row["kasus_selesai"] or 0),
            "kasus_melewati_sla": int(row["kasus_melewati_sla"] or 0),
            "kasus_ber_tenggat": int(row["kasus_ber_tenggat"] or 0),
            "kasus_patuh_sla": int(row["kasus_patuh_sla"] or 0),
            "kasus_terrespons": int(row["kasus_terrespons"] or 0),
            "avg_response_hours": (
                round(float(row["avg_response_hours"]), 2)
                if row["avg_response_hours"] is not None
                else None
            ),
            "avg_resolution_days": (
                round(float(row["avg_resolution_days"]), 2)
                if row["avg_resolution_days"] is not None
                else None
            ),
        }

    @classmethod
    async def get_case_and_sla_charts(
        cls,
        session: AsyncSession,
        ctx: ResolvedReportContext,
    ) -> Dict[str, Any]:
        conds = cls._aspirasi_conditions(
            ctx,
            start_utc=ctx.period_start_utc,
            end_utc=ctx.period_end_utc,
            cases_only=True,
        )
        now_naive = naive_utc(ctx.generated_at_utc)
        breach = cls._sla_breach_expr(now_naive)
        granularity = resolve_trend_granularity(ctx)

        opened_expr = func.coalesce(Aspirasi.dipromosikan_pada, Aspirasi.created_at)
        opened_bucket = _mysql_bucket_expr(opened_expr, granularity)
        opened_rows = (
            await session.execute(
                select(opened_bucket.label("bucket"), func.count(Aspirasi.id).label("cnt"))
                .where(*conds)
                .group_by(opened_bucket)
                .order_by(opened_bucket.asc())
            )
        ).mappings().all()

        closed_bucket = _mysql_bucket_expr(Aspirasi.selesai_pada, granularity)
        closed_conds = cls._aspirasi_conditions(
            ctx,
            start_utc=ctx.period_start_utc,
            end_utc=ctx.period_end_utc,
            cases_only=True,
            apply_date_on=Aspirasi.selesai_pada,
        )
        closed_rows = (
            await session.execute(
                select(closed_bucket.label("bucket"), func.count(Aspirasi.id).label("cnt"))
                .where(
                    *closed_conds,
                    Aspirasi.status == StatusAspirasi.SELESAI,
                    Aspirasi.selesai_pada.is_not(None),
                )
                .group_by(closed_bucket)
                .order_by(closed_bucket.asc())
            )
        ).mappings().all()

        status_rows = (
            await session.execute(
                select(Aspirasi.status.label("status"), func.count(Aspirasi.id).label("total"))
                .where(*conds)
                .group_by(Aspirasi.status)
            )
        ).mappings().all()

        unit_label, unit_group_cols = build_target_unit_grouping(
            Aspirasi.unit_tujuan_id,
            Aspirasi.unit_tujuan,
        )
        unit_rows = (
            await session.execute(
                select(unit_label.label("label"), func.count(Aspirasi.id).label("total"))
                .select_from(Aspirasi)
                .outerjoin(UnitTujuan, Aspirasi.unit_tujuan_id == UnitTujuan.id)
                .where(*conds)
                .group_by(*unit_group_cols)
                .order_by(func.count(Aspirasi.id).desc(), unit_label.asc())
            )
        ).mappings().all()

        pic_name = func.coalesce(Pengguna.nama, "Belum Ditugaskan").label("pic_nama")
        pic_rows = (
            await session.execute(
                select(
                    pic_name,
                    func.count(Aspirasi.id).label("total"),
                    func.coalesce(
                        func.sum(case((Aspirasi.status.in_(ACTIVE_CASE_STATUSES), 1), else_=0)),
                        0,
                    ).label("aktif"),
                    func.coalesce(
                        func.sum(case((Aspirasi.status == StatusAspirasi.SELESAI, 1), else_=0)),
                        0,
                    ).label("selesai"),
                    func.coalesce(func.sum(case((breach, 1), else_=0)), 0).label("melewati_sla"),
                    func.coalesce(
                        func.sum(
                            case((and_(Aspirasi.tenggat_sla.is_not(None), ~breach), 1), else_=0)
                        ),
                        0,
                    ).label("patuh_sla"),
                    func.avg(
                        case(
                            (
                                and_(
                                    Aspirasi.status == StatusAspirasi.SELESAI,
                                    Aspirasi.selesai_pada.is_not(None),
                                ),
                                func.timestampdiff(
                                    text("HOUR"),
                                    Aspirasi.created_at,
                                    Aspirasi.selesai_pada,
                                )
                                / 24.0,
                            ),
                            else_=None,
                        )
                    ).label("avg_res_days"),
                )
                .select_from(Aspirasi)
                .outerjoin(Pengguna, Aspirasi.penanggung_jawab_id == Pengguna.id)
                .where(*conds)
                .group_by(Aspirasi.penanggung_jawab_id, Pengguna.nama)
                .order_by(func.count(Aspirasi.id).desc(), pic_name.asc())
            )
        ).mappings().all()

        cat_perf_rows = (
            await session.execute(
                select(
                    func.coalesce(Kategori.nama, "Belum Dikategorikan").label("label"),
                    func.count(Aspirasi.id).label("total"),
                    func.coalesce(
                        func.sum(case((Aspirasi.status == StatusAspirasi.SELESAI, 1), else_=0)),
                        0,
                    ).label("selesai"),
                    func.coalesce(func.sum(case((breach, 1), else_=0)), 0).label("melewati_sla"),
                    func.avg(
                        case(
                            (
                                and_(
                                    Aspirasi.status == StatusAspirasi.SELESAI,
                                    Aspirasi.selesai_pada.is_not(None),
                                ),
                                func.timestampdiff(
                                    text("HOUR"),
                                    Aspirasi.created_at,
                                    Aspirasi.selesai_pada,
                                )
                                / 24.0,
                            ),
                            else_=None,
                        )
                    ).label("avg_res_days"),
                )
                .select_from(Aspirasi)
                .outerjoin(Kategori, Aspirasi.kategori_id == Kategori.id)
                .where(*conds)
                .group_by(Aspirasi.kategori_id, Kategori.nama)
                .order_by(func.count(Aspirasi.id).desc(), Kategori.nama.asc())
            )
        ).mappings().all()

        sla_bucket_stmt = select(
            func.coalesce(
                func.sum(
                    case(
                        (
                            and_(
                                Aspirasi.tenggat_sla.is_not(None),
                                Aspirasi.status == StatusAspirasi.SELESAI,
                                Aspirasi.selesai_pada.is_not(None),
                                Aspirasi.selesai_pada <= Aspirasi.tenggat_sla,
                            ),
                            1,
                        ),
                        else_=0,
                    )
                ),
                0,
            ).label("sesuai_sla_selesai"),
            func.coalesce(
                func.sum(
                    case(
                        (
                            and_(
                                Aspirasi.tenggat_sla.is_not(None),
                                Aspirasi.status != StatusAspirasi.SELESAI,
                                Aspirasi.tenggat_sla >= now_naive,
                            ),
                            1,
                        ),
                        else_=0,
                    )
                ),
                0,
            ).label("aktif_dalam_batas"),
            func.coalesce(func.sum(case((breach, 1), else_=0)), 0).label("melewati_sla"),
            func.coalesce(
                func.sum(case((Aspirasi.tenggat_sla.is_(None), 1), else_=0)),
                0,
            ).label("tanpa_tenggat"),
        ).where(*conds)
        sla_buckets = dict((await session.execute(sla_bucket_stmt)).mappings().one())

        # Period trend specifically measuring SLA compliance rate & avg resolution days by created_at bucket
        created_bucket = _mysql_bucket_expr(Aspirasi.created_at, granularity)
        sla_trend_rows = (
            await session.execute(
                select(
                    created_bucket.label("bucket"),
                    func.count(Aspirasi.id).label("total"),
                    func.coalesce(
                        func.sum(case((Aspirasi.tenggat_sla.is_not(None), 1), else_=0)),
                        0,
                    ).label("ber_tenggat"),
                    func.coalesce(
                        func.sum(
                            case((and_(Aspirasi.tenggat_sla.is_not(None), ~breach), 1), else_=0)
                        ),
                        0,
                    ).label("patuh_sla"),
                    func.coalesce(func.sum(case((breach, 1), else_=0)), 0).label("melewati_sla"),
                    func.avg(
                        case(
                            (
                                and_(
                                    Aspirasi.status == StatusAspirasi.SELESAI,
                                    Aspirasi.selesai_pada.is_not(None),
                                ),
                                func.timestampdiff(
                                    text("HOUR"),
                                    Aspirasi.created_at,
                                    Aspirasi.selesai_pada,
                                )
                                / 24.0,
                            ),
                            else_=None,
                        )
                    ).label("avg_res_days"),
                )
                .where(*conds)
                .group_by(created_bucket)
                .order_by(created_bucket.asc())
            )
        ).mappings().all()

        dur_hours = func.timestampdiff(text("HOUR"), Aspirasi.created_at, Aspirasi.selesai_pada)
        dur_dist_stmt = select(
            func.coalesce(
                func.sum(
                    case(
                        (
                            and_(
                                Aspirasi.status == StatusAspirasi.SELESAI,
                                Aspirasi.selesai_pada.is_not(None),
                                dur_hours <= 24,
                            ),
                            1,
                        ),
                        else_=0,
                    )
                ),
                0,
            ).label("under_24h"),
            func.coalesce(
                func.sum(
                    case(
                        (
                            and_(
                                Aspirasi.status == StatusAspirasi.SELESAI,
                                Aspirasi.selesai_pada.is_not(None),
                                dur_hours > 24,
                                dur_hours <= 72,
                            ),
                            1,
                        ),
                        else_=0,
                    )
                ),
                0,
            ).label("days_1_3"),
            func.coalesce(
                func.sum(
                    case(
                        (
                            and_(
                                Aspirasi.status == StatusAspirasi.SELESAI,
                                Aspirasi.selesai_pada.is_not(None),
                                dur_hours > 72,
                                dur_hours <= 168,
                            ),
                            1,
                        ),
                        else_=0,
                    )
                ),
                0,
            ).label("days_3_7"),
            func.coalesce(
                func.sum(
                    case(
                        (
                            and_(
                                Aspirasi.status == StatusAspirasi.SELESAI,
                                Aspirasi.selesai_pada.is_not(None),
                                dur_hours > 168,
                            ),
                            1,
                        ),
                        else_=0,
                    )
                ),
                0,
            ).label("over_7_days"),
            func.coalesce(
                func.sum(case((Aspirasi.status != StatusAspirasi.SELESAI, 1), else_=0)),
                0,
            ).label("belum_selesai"),
        ).where(*conds)
        dur_dist = dict((await session.execute(dur_dist_stmt)).mappings().one())

        return {
            "granularity": granularity,
            "opened_by_bucket": {
                str(r["bucket"]): int(r["cnt"] or 0)
                for r in opened_rows
                if r["bucket"] is not None
            },
            "closed_by_bucket": {
                str(r["bucket"]): int(r["cnt"] or 0)
                for r in closed_rows
                if r["bucket"] is not None
            },
            "statuses": [
                {
                    "label": r["status"].value if hasattr(r["status"], "value") else str(r["status"]),
                    "total": int(r["total"] or 0),
                }
                for r in status_rows
            ],
            "target_units": [
                {"label": str(r["label"]), "total": int(r["total"] or 0)} for r in unit_rows
            ],
            "pic_performance": [dict(r) for r in pic_rows],
            "category_performance": [dict(r) for r in cat_perf_rows],
            "sla_buckets": {k: int(v or 0) for k, v in sla_buckets.items()},
            "sla_trend": [dict(r) for r in sla_trend_rows if r["bucket"] is not None],
            "duration_distribution": {k: int(v or 0) for k, v in dur_dist.items()},
        }

    @classmethod
    def _build_case_row_stmt(cls, ctx: ResolvedReportContext):
        conds = cls._aspirasi_conditions(
            ctx,
            start_utc=ctx.period_start_utc,
            end_utc=ctx.period_end_utc,
            cases_only=True,
        )
        return (
            select(
                Aspirasi.id.label("id"),
                Aspirasi.kode_pelacakan.label("kode_pelacakan"),
                Aspirasi.nomor_kasus.label("nomor_kasus"),
                Aspirasi.created_at.label("created_at"),
                Aspirasi.dipromosikan_pada.label("dipromosikan_pada"),
                Kategori.nama.label("kategori_nama"),
                Aspirasi.urgensi.label("urgensi"),
                Aspirasi.unit_tujuan.label("unit_tujuan"),
                Pengguna.nama.label("penanggung_jawab_nama"),
                Aspirasi.status.label("status"),
                Aspirasi.direspons_pertama_pada.label("direspons_pertama_pada"),
                Aspirasi.tenggat_sla.label("tenggat_sla"),
                Aspirasi.selesai_pada.label("selesai_pada"),
                Aspirasi.hasil_akhir.label("hasil_akhir"),
                Aspirasi.mode_identitas.label("mode_identitas"),
                Aspirasi.is_rahasia.label("is_rahasia"),
                Aspirasi.nama_pelapor.label("nama_pelapor"),
                Aspirasi.nim_pelapor.label("nim_pelapor"),
            )
            .select_from(Aspirasi)
            .outerjoin(Kategori, Aspirasi.kategori_id == Kategori.id)
            .outerjoin(Pengguna, Aspirasi.penanggung_jawab_id == Pengguna.id)
            .where(*conds)
            .order_by(Aspirasi.created_at.desc(), Aspirasi.id.desc())
        )

    # -----------------------------------------------------------------------
    # D. Pemetaan Isu Queries
    # -----------------------------------------------------------------------

    @classmethod
    def _recommendation_conditions(
        cls,
        ctx: ResolvedReportContext,
        *,
        start_utc: Optional[datetime],
        end_utc: Optional[datetime],
    ) -> list[Any]:
        conds: list[Any] = [RekomendasiIsu.deleted_at.is_(None)]
        if start_utc is not None:
            conds.append(RekomendasiIsu.created_at >= naive_utc(start_utc))
        if end_utc is not None:
            conds.append(RekomendasiIsu.created_at <= naive_utc(end_utc))
        if ctx.kategori_id is not None:
            conds.append(RekomendasiIsu.kategori_id == ctx.kategori_id)
        if ctx.urgensi is not None:
            conds.append(RekomendasiIsu.urgensi == UrgensiAspirasi(ctx.urgensi))
        unit_spec = cls._unit_spec(ctx)
        if unit_spec is not None:
            unit_cond = build_target_unit_condition(
                RekomendasiIsu.unit_tujuan_id,
                RekomendasiIsu.unit_tujuan,
                unit_spec,
            )
            if unit_cond is not None:
                conds.append(unit_cond)
        if ctx.recommendation_status is not None:
            conds.append(RekomendasiIsu.status == StatusRekomendasiIsu(ctx.recommendation_status))
        return conds

    @classmethod
    async def get_pemetaan_isu_metrics(
        cls,
        session: AsyncSession,
        ctx: ResolvedReportContext,
        *,
        start_utc: Optional[datetime],
        end_utc: Optional[datetime],
        precomputed_charts: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        asp_conds = cls._aspirasi_conditions(ctx, start_utc=start_utc, end_utc=end_utc)
        rec_conds = cls._recommendation_conditions(ctx, start_utc=start_utc, end_utc=end_utc)

        asp_stmt = select(
            func.count(Aspirasi.id).label("total_isu"),
            func.coalesce(
                func.sum(
                    case(
                        (
                            Aspirasi.urgensi.in_(
                                (UrgensiAspirasi.TINGGI, UrgensiAspirasi.KRITIS)
                            ),
                            1,
                        ),
                        else_=0,
                    )
                ),
                0,
            ).label("tinggi_kritis"),
        ).where(*asp_conds)
        asp_row = dict((await session.execute(asp_stmt)).mappings().one())

        rec_count = int(
            (await session.execute(select(func.count(RekomendasiIsu.id)).where(*rec_conds)))
            .scalar_one()
            or 0
        )

        if precomputed_charts is not None:
            cats = precomputed_charts.get("categories") or []
            units = precomputed_charts.get("target_units") or []
            dom_cat = (
                {"nama": cats[0]["label"], "cnt": cats[0]["total"]}
                if cats
                else None
            )
            dom_unit = (
                {"unit_nama": units[0]["label"], "cnt": units[0]["total"]}
                if units
                else None
            )
        else:
            dom_cat = (
                await session.execute(
                    select(
                        func.coalesce(Kategori.nama, "Belum Dikategorikan").label("nama"),
                        func.count(Aspirasi.id).label("cnt"),
                    )
                    .select_from(Aspirasi)
                    .outerjoin(Kategori, Aspirasi.kategori_id == Kategori.id)
                    .where(*asp_conds)
                    .group_by(Aspirasi.kategori_id, Kategori.nama)
                    .order_by(func.count(Aspirasi.id).desc(), Kategori.nama.asc())
                    .limit(1)
                )
            ).mappings().first()

            unit_label, unit_group_cols = build_target_unit_grouping(
                Aspirasi.unit_tujuan_id,
                Aspirasi.unit_tujuan,
            )
            dom_unit = (
                await session.execute(
                    select(unit_label.label("unit_nama"), func.count(Aspirasi.id).label("cnt"))
                    .select_from(Aspirasi)
                    .outerjoin(UnitTujuan, Aspirasi.unit_tujuan_id == UnitTujuan.id)
                    .where(*asp_conds)
                    .group_by(*unit_group_cols)
                    .order_by(func.count(Aspirasi.id).desc(), unit_label.asc())
                    .limit(1)
                )
            ).mappings().first()

        return {
            "total_isu": int(asp_row["total_isu"] or 0),
            "tinggi_kritis": int(asp_row["tinggi_kritis"] or 0),
            "total_rekomendasi": rec_count,
            "dominant_category_name": str(dom_cat["nama"]) if dom_cat else None,
            "dominant_category_count": int(dom_cat["cnt"]) if dom_cat else 0,
            "dominant_unit_name": str(dom_unit["unit_nama"]) if dom_unit else None,
            "dominant_unit_count": int(dom_unit["cnt"]) if dom_unit else 0,
        }

    @classmethod
    async def get_pemetaan_isu_charts(
        cls,
        session: AsyncSession,
        ctx: ResolvedReportContext,
    ) -> Dict[str, Any]:
        asp_conds = cls._aspirasi_conditions(
            ctx,
            start_utc=ctx.period_start_utc,
            end_utc=ctx.period_end_utc,
        )
        rec_conds = cls._recommendation_conditions(
            ctx,
            start_utc=ctx.period_start_utc,
            end_utc=ctx.period_end_utc,
        )
        granularity = resolve_trend_granularity(ctx)
        bucket_expr = _mysql_bucket_expr(Aspirasi.created_at, granularity)

        cat_rows = (
            await session.execute(
                select(
                    Aspirasi.kategori_id.label("kategori_id"),
                    func.coalesce(Kategori.nama, "Belum Dikategorikan").label("label"),
                    func.count(Aspirasi.id).label("total"),
                )
                .select_from(Aspirasi)
                .outerjoin(Kategori, Aspirasi.kategori_id == Kategori.id)
                .where(*asp_conds)
                .group_by(Aspirasi.kategori_id, Kategori.nama)
                .order_by(func.count(Aspirasi.id).desc(), Kategori.nama.asc())
            )
        ).mappings().all()

        rec_by_cat_rows = (
            await session.execute(
                select(
                    RekomendasiIsu.kategori_id.label("kategori_id"),
                    func.coalesce(Kategori.nama, "Lainnya").label("label"),
                    func.count(RekomendasiIsu.id).label("total"),
                )
                .select_from(RekomendasiIsu)
                .outerjoin(Kategori, RekomendasiIsu.kategori_id == Kategori.id)
                .where(*rec_conds)
                .group_by(RekomendasiIsu.kategori_id, Kategori.nama)
            )
        ).mappings().all()

        urg_rows = (
            await session.execute(
                select(Aspirasi.urgensi.label("urgensi"), func.count(Aspirasi.id).label("total"))
                .where(*asp_conds)
                .group_by(Aspirasi.urgensi)
            )
        ).mappings().all()

        unit_label, unit_group_cols = build_target_unit_grouping(
            Aspirasi.unit_tujuan_id,
            Aspirasi.unit_tujuan,
        )
        unit_rows = (
            await session.execute(
                select(unit_label.label("label"), func.count(Aspirasi.id).label("total"))
                .select_from(Aspirasi)
                .outerjoin(UnitTujuan, Aspirasi.unit_tujuan_id == UnitTujuan.id)
                .where(*asp_conds)
                .group_by(*unit_group_cols)
                .order_by(func.count(Aspirasi.id).desc(), unit_label.asc())
            )
        ).mappings().all()

        fac_label = func.coalesce(
            Fakultas.nama,
            Aspirasi.fakultas,
            LokasiKejadian.nama_gedung,
            Aspirasi.lokasi_lainnya,
            Aspirasi.kampus,
            "Tidak Dicantumkan",
        ).label("label")
        fac_rows = (
            await session.execute(
                select(fac_label, func.count(Aspirasi.id).label("total"))
                .select_from(Aspirasi)
                .outerjoin(Fakultas, Aspirasi.fakultas_id == Fakultas.id)
                .outerjoin(LokasiKejadian, Aspirasi.lokasi_id == LokasiKejadian.id)
                .where(*asp_conds)
                .group_by(fac_label)
                .order_by(func.count(Aspirasi.id).desc(), fac_label.asc())
            )
        ).mappings().all()

        trend_rows = (
            await session.execute(
                select(bucket_expr.label("bucket"), func.count(Aspirasi.id).label("total"))
                .where(*asp_conds)
                .group_by(bucket_expr)
                .order_by(bucket_expr.asc())
            )
        ).mappings().all()

        return {
            "granularity": granularity,
            "categories": [dict(r) for r in cat_rows],
            "recommendations_by_category": {
                str(r["label"]): int(r["total"] or 0) for r in rec_by_cat_rows
            },
            "urgencies": [
                {
                    "label": r["urgensi"].value if hasattr(r["urgensi"], "value") else str(r["urgensi"]),
                    "total": int(r["total"] or 0),
                }
                for r in urg_rows
            ],
            "target_units": [
                {"label": str(r["label"]), "total": int(r["total"] or 0)} for r in unit_rows
            ],
            "faculties_or_locations": [
                {"label": str(r["label"]), "total": int(r["total"] or 0)} for r in fac_rows
            ],
            "trend": [
                {"period": str(r["bucket"]), "total": int(r["total"] or 0)}
                for r in trend_rows
                if r["bucket"] is not None
            ],
        }

    @classmethod
    def _build_pemetaan_isu_row_stmt(cls, ctx: ResolvedReportContext):
        """Aggregated issue clusters joined with strategic recommendations (zero PII)."""
        asp_conds = cls._aspirasi_conditions(
            ctx,
            start_utc=ctx.period_start_utc,
            end_utc=ctx.period_end_utc,
        )
        rec_conds = cls._recommendation_conditions(
            ctx,
            start_utc=ctx.period_start_utc,
            end_utc=ctx.period_end_utc,
        )
        unit_rec_alias = aliased(UnitTujuan)
        rec_unit_label_expr = func.coalesce(
            unit_rec_alias.nama,
            RekomendasiIsu.unit_tujuan,
            "Belum Ditentukan",
        )
        asp_unit_label_expr, asp_unit_group_cols = build_target_unit_grouping(
            Aspirasi.unit_tujuan_id,
            Aspirasi.unit_tujuan,
        )

        # Aggregate aspiration volume per (kategori_id, unit_id/legacy, urgensi) using relational unit_tujuan_id
        asp_legacy_unit_expr = case(
            (Aspirasi.unit_tujuan_id.is_(None), func.coalesce(Aspirasi.unit_tujuan, "Belum Ditentukan")),
            else_=None,
        )
        rec_legacy_unit_expr = case(
            (
                RekomendasiIsu.unit_tujuan_id.is_(None),
                func.coalesce(RekomendasiIsu.unit_tujuan, "Belum Ditentukan"),
            ),
            else_=None,
        )
        asp_counts_subq = (
            select(
                Aspirasi.kategori_id.label("agg_kat_id"),
                Aspirasi.unit_tujuan_id.label("agg_unit_id"),
                asp_legacy_unit_expr.label("agg_legacy_unit"),
                Aspirasi.urgensi.label("agg_urgensi"),
                func.count(Aspirasi.id).label("jumlah_aspirasi"),
            )
            .where(*asp_conds)
            .group_by(
                Aspirasi.kategori_id,
                Aspirasi.unit_tujuan_id,
                asp_legacy_unit_expr,
                Aspirasi.urgensi,
            )
            .subquery("asp_issue_counts")
        )
        if ctx.recommendation_status is not None:
            return (
                select(
                    Kategori.nama.label("kategori_nama"),
                    func.coalesce(asp_counts_subq.c.jumlah_aspirasi, 0).label("jumlah_aspirasi"),
                    RekomendasiIsu.urgensi.label("urgensi"),
                    rec_unit_label_expr.label("unit_tujuan"),
                    RekomendasiIsu.cakupan_kampus.label("cakupan_kampus"),
                    RekomendasiIsu.kode.label("kode_rekomendasi"),
                    RekomendasiIsu.judul.label("judul_rekomendasi"),
                    RekomendasiIsu.status.label("status_rekomendasi"),
                )
                .select_from(RekomendasiIsu)
                .join(Kategori, RekomendasiIsu.kategori_id == Kategori.id)
                .outerjoin(unit_rec_alias, RekomendasiIsu.unit_tujuan_id == unit_rec_alias.id)
                .outerjoin(
                    asp_counts_subq,
                    and_(
                        RekomendasiIsu.kategori_id == asp_counts_subq.c.agg_kat_id,
                        or_(
                            RekomendasiIsu.unit_tujuan_id == asp_counts_subq.c.agg_unit_id,
                            and_(
                                RekomendasiIsu.unit_tujuan_id.is_(None),
                                asp_counts_subq.c.agg_unit_id.is_(None),
                                rec_legacy_unit_expr == asp_counts_subq.c.agg_legacy_unit,
                            ),
                        ),
                        RekomendasiIsu.urgensi == asp_counts_subq.c.agg_urgensi,
                    ),
                )
                .where(*rec_conds)
                .order_by(RekomendasiIsu.created_at.desc(), RekomendasiIsu.id.desc())
            )

        rec_subq = (
            select(
                RekomendasiIsu.kategori_id.label("rec_kat_id"),
                RekomendasiIsu.unit_tujuan_id.label("rec_unit_id"),
                rec_legacy_unit_expr.label("rec_legacy_unit"),
                RekomendasiIsu.urgensi.label("rec_urgensi"),
                func.max(RekomendasiIsu.kode).label("kode_rekomendasi"),
                func.max(RekomendasiIsu.judul).label("judul_rekomendasi"),
                func.max(RekomendasiIsu.cakupan_kampus).label("cakupan_kampus"),
                func.max(cast(RekomendasiIsu.status, String(50))).label("status_rekomendasi"),
            )
            .where(*rec_conds)
            .group_by(
                RekomendasiIsu.kategori_id,
                RekomendasiIsu.unit_tujuan_id,
                rec_legacy_unit_expr,
                RekomendasiIsu.urgensi,
            )
            .subquery("rec_cluster_map")
        )
        campus_expr = func.coalesce(
            rec_subq.c.cakupan_kampus,
            func.max(
                func.coalesce(
                    Fakultas.nama,
                    LokasiKejadian.nama_gedung,
                    Aspirasi.kampus,
                    "Lintas Kampus UMS",
                )
            ),
        ).label("cakupan_kampus")
        return (
            select(
                func.coalesce(Kategori.nama, "Belum Dikategorikan").label("kategori_nama"),
                func.count(Aspirasi.id).label("jumlah_aspirasi"),
                Aspirasi.urgensi.label("urgensi"),
                asp_unit_label_expr.label("unit_tujuan"),
                campus_expr,
                rec_subq.c.kode_rekomendasi.label("kode_rekomendasi"),
                rec_subq.c.judul_rekomendasi.label("judul_rekomendasi"),
                rec_subq.c.status_rekomendasi.label("status_rekomendasi"),
            )
            .select_from(Aspirasi)
            .outerjoin(Kategori, Aspirasi.kategori_id == Kategori.id)
            .outerjoin(UnitTujuan, Aspirasi.unit_tujuan_id == UnitTujuan.id)
            .outerjoin(Fakultas, Aspirasi.fakultas_id == Fakultas.id)
            .outerjoin(LokasiKejadian, Aspirasi.lokasi_id == LokasiKejadian.id)
            .outerjoin(
                rec_subq,
                and_(
                    Aspirasi.kategori_id == rec_subq.c.rec_kat_id,
                    or_(
                        Aspirasi.unit_tujuan_id == rec_subq.c.rec_unit_id,
                        and_(
                            Aspirasi.unit_tujuan_id.is_(None),
                            rec_subq.c.rec_unit_id.is_(None),
                            asp_legacy_unit_expr == rec_subq.c.rec_legacy_unit,
                        ),
                    ),
                    Aspirasi.urgensi == rec_subq.c.rec_urgensi,
                ),
            )
            .where(*asp_conds)
            .group_by(
                Aspirasi.kategori_id,
                Kategori.nama,
                Aspirasi.urgensi,
                *asp_unit_group_cols,
                rec_subq.c.cakupan_kampus,
                rec_subq.c.kode_rekomendasi,
                rec_subq.c.judul_rekomendasi,
                rec_subq.c.status_rekomendasi,
            )
            .order_by(func.count(Aspirasi.id).desc(), Kategori.nama.asc(), Aspirasi.urgensi.asc())
        )

    # -----------------------------------------------------------------------
    # E. Aktivitas Advokasi Queries
    # -----------------------------------------------------------------------

    @classmethod
    def _audience_conditions(
        cls,
        ctx: ResolvedReportContext,
        *,
        start_utc: Optional[datetime],
        end_utc: Optional[datetime],
    ) -> list[Any]:
        conds: list[Any] = [Audiensi.deleted_at.is_(None)]
        if start_utc is not None:
            conds.append(Audiensi.tanggal >= naive_utc(start_utc).date())
        if end_utc is not None:
            conds.append(Audiensi.tanggal <= naive_utc(end_utc).date())
        unit_spec = cls._unit_spec(ctx)
        if unit_spec is not None:
            unit_cond = build_target_unit_condition(
                Audiensi.unit_tujuan_id,
                Audiensi.unit_tujuan,
                unit_spec,
            )
            if unit_cond is not None:
                conds.append(unit_cond)
        if ctx.status is not None and ctx.status in {m.value for m in StatusAudiensi}:
            conds.append(Audiensi.status == StatusAudiensi(ctx.status))
        elif ctx.status is not None:
            # Explicit status only belongs to agenda_parlemen -> match none on audiensi
            conds.append(literal(False))
        return conds

    @classmethod
    def _agenda_conditions(
        cls,
        ctx: ResolvedReportContext,
        *,
        start_utc: Optional[datetime],
        end_utc: Optional[datetime],
    ) -> list[Any]:
        conds: list[Any] = [AgendaParlemen.deleted_at.is_(None)]
        if start_utc is not None:
            conds.append(AgendaParlemen.tanggal >= naive_utc(start_utc).date())
        if end_utc is not None:
            conds.append(AgendaParlemen.tanggal <= naive_utc(end_utc).date())
        unit_spec = cls._unit_spec(ctx)
        if unit_spec is not None:
            conds.append(func.lower(AgendaParlemen.penyelenggara).in_(unit_spec.match_names))
        if ctx.status is not None and ctx.status in {m.value for m in StatusAgendaParlemen}:
            conds.append(AgendaParlemen.status == StatusAgendaParlemen(ctx.status))
        elif ctx.status is not None:
            conds.append(literal(False))
        return conds

    @classmethod
    async def get_aktivitas_advokasi_metrics(
        cls,
        session: AsyncSession,
        ctx: ResolvedReportContext,
        *,
        start_utc: Optional[datetime],
        end_utc: Optional[datetime],
    ) -> Dict[str, int]:
        act_type = ctx.activity_type or ActivityTypeFilter.ALL

        aud_metrics = {
            "total_audiensi": 0,
            "audiensi_terlaksana": 0,
            "audiensi_terjadwal": 0,
            "audiensi_menunggu_tl": 0,
        }
        if act_type in (ActivityTypeFilter.ALL, ActivityTypeFilter.AUDIENSI):
            aud_conds = cls._audience_conditions(ctx, start_utc=start_utc, end_utc=end_utc)
            aud_row = (
                await session.execute(
                    select(
                        func.count(Audiensi.id).label("total_audiensi"),
                        func.coalesce(
                            func.sum(
                                case((Audiensi.status == StatusAudiensi.TERLAKSANA, 1), else_=0)
                            ),
                            0,
                        ).label("audiensi_terlaksana"),
                        func.coalesce(
                            func.sum(
                                case((Audiensi.status == StatusAudiensi.TERJADWAL, 1), else_=0)
                            ),
                            0,
                        ).label("audiensi_terjadwal"),
                        func.coalesce(
                            func.sum(
                                case(
                                    (
                                        Audiensi.status == StatusAudiensi.MENUNGGU_TINDAK_LANJUT,
                                        1,
                                    ),
                                    else_=0,
                                )
                            ),
                            0,
                        ).label("audiensi_menunggu_tl"),
                    ).where(*aud_conds)
                )
            ).mappings().one()
            aud_metrics = {k: int(v or 0) for k, v in aud_row.items()}

        total_agenda = 0
        if act_type in (ActivityTypeFilter.ALL, ActivityTypeFilter.AGENDA):
            ag_conds = cls._agenda_conditions(ctx, start_utc=start_utc, end_utc=end_utc)
            total_agenda = int(
                (await session.execute(select(func.count(AgendaParlemen.id)).where(*ag_conds)))
                .scalar_one()
                or 0
            )

        return {
            **aud_metrics,
            "total_agenda_parlemen": total_agenda,
            "total_aktivitas": aud_metrics["total_audiensi"] + total_agenda,
        }

    @classmethod
    async def get_aktivitas_advokasi_charts(
        cls,
        session: AsyncSession,
        ctx: ResolvedReportContext,
    ) -> Dict[str, Any]:
        act_type = ctx.activity_type or ActivityTypeFilter.ALL
        granularity = resolve_trend_granularity(ctx)

        aud_by_bucket: Dict[str, int] = {}
        aud_statuses: list[dict[str, Any]] = []
        if act_type in (ActivityTypeFilter.ALL, ActivityTypeFilter.AUDIENSI):
            aud_conds = cls._audience_conditions(
                ctx,
                start_utc=ctx.period_start_utc,
                end_utc=ctx.period_end_utc,
            )
            aud_bucket_expr = _mysql_bucket_expr(Audiensi.tanggal, granularity)
            for r in (
                await session.execute(
                    select(aud_bucket_expr.label("bucket"), func.count(Audiensi.id).label("cnt"))
                    .where(*aud_conds)
                    .group_by(aud_bucket_expr)
                    .order_by(aud_bucket_expr.asc())
                )
            ).mappings().all():
                if r["bucket"] is not None:
                    aud_by_bucket[str(r["bucket"])] = int(r["cnt"] or 0)

            aud_statuses = [
                {
                    "label": r["status"].value if hasattr(r["status"], "value") else str(r["status"]),
                    "total": int(r["cnt"] or 0),
                }
                for r in (
                    await session.execute(
                        select(Audiensi.status.label("status"), func.count(Audiensi.id).label("cnt"))
                        .where(*aud_conds)
                        .group_by(Audiensi.status)
                    )
                ).mappings().all()
            ]

        ag_by_bucket: Dict[str, int] = {}
        ag_types: list[dict[str, Any]] = []
        if act_type in (ActivityTypeFilter.ALL, ActivityTypeFilter.AGENDA):
            ag_conds = cls._agenda_conditions(
                ctx,
                start_utc=ctx.period_start_utc,
                end_utc=ctx.period_end_utc,
            )
            ag_bucket_expr = _mysql_bucket_expr(AgendaParlemen.tanggal, granularity)
            for r in (
                await session.execute(
                    select(
                        ag_bucket_expr.label("bucket"),
                        func.count(AgendaParlemen.id).label("cnt"),
                    )
                    .where(*ag_conds)
                    .group_by(ag_bucket_expr)
                    .order_by(ag_bucket_expr.asc())
                )
            ).mappings().all():
                if r["bucket"] is not None:
                    ag_by_bucket[str(r["bucket"])] = int(r["cnt"] or 0)

            ag_types = [
                {"label": str(r["jenis"]), "total": int(r["cnt"] or 0)}
                for r in (
                    await session.execute(
                        select(
                            AgendaParlemen.jenis.label("jenis"),
                            func.count(AgendaParlemen.id).label("cnt"),
                        )
                        .where(*ag_conds)
                        .group_by(AgendaParlemen.jenis)
                        .order_by(func.count(AgendaParlemen.id).desc(), AgendaParlemen.jenis.asc())
                    )
                ).mappings().all()
            ]

        return {
            "granularity": granularity,
            "audiensi_by_bucket": aud_by_bucket,
            "agenda_by_bucket": ag_by_bucket,
            "audience_statuses": aud_statuses,
            "agenda_types": ag_types,
        }

    @classmethod
    def _build_aktivitas_advokasi_row_stmt(cls, ctx: ResolvedReportContext):
        act_type = ctx.activity_type or ActivityTypeFilter.ALL
        aud_conds = cls._audience_conditions(
            ctx,
            start_utc=ctx.period_start_utc,
            end_utc=ctx.period_end_utc,
        )
        ag_conds = cls._agenda_conditions(
            ctx,
            start_utc=ctx.period_start_utc,
            end_utc=ctx.period_end_utc,
        )
        link_counts = (
            select(
                AudiensiAspirasi.audiensi_id.label("aud_id"),
                func.count(AudiensiAspirasi.aspirasi_id).label("linked_count"),
            )
            .group_by(AudiensiAspirasi.audiensi_id)
            .subquery("aud_asp_cnt")
        )
        aud_q = (
            select(
                Audiensi.id.label("item_id"),
                literal("Audiensi Kampus").label("jenis_aktivitas"),
                Audiensi.judul.label("judul"),
                Audiensi.tanggal.label("tanggal"),
                Audiensi.lokasi.label("lokasi"),
                Audiensi.unit_tujuan.label("unit_atau_penyelenggara"),
                cast(Audiensi.status, String(60)).label("status"),
                func.coalesce(link_counts.c.linked_count, 0).label("jumlah_aspirasi_terkait"),
            )
            .select_from(Audiensi)
            .outerjoin(link_counts, Audiensi.id == link_counts.c.aud_id)
            .where(*aud_conds)
        )
        ag_q = (
            select(
                AgendaParlemen.id.label("item_id"),
                func.concat(literal("Agenda: "), AgendaParlemen.jenis).label("jenis_aktivitas"),
                AgendaParlemen.judul.label("judul"),
                AgendaParlemen.tanggal.label("tanggal"),
                AgendaParlemen.lokasi.label("lokasi"),
                func.coalesce(AgendaParlemen.penyelenggara, "Komisi I DPM UMS").label(
                    "unit_atau_penyelenggara"
                ),
                cast(AgendaParlemen.status, String(60)).label("status"),
                literal(0).label("jumlah_aspirasi_terkait"),
            )
            .where(*ag_conds)
        )

        if act_type == ActivityTypeFilter.AUDIENSI:
            union_sub = aud_q.subquery("adv_rows")
        elif act_type == ActivityTypeFilter.AGENDA:
            union_sub = ag_q.subquery("adv_rows")
        else:
            union_sub = union_all(aud_q, ag_q).subquery("adv_rows")

        return select(union_sub).order_by(
            union_sub.c.tanggal.desc(),
            union_sub.c.jenis_aktivitas.asc(),
            union_sub.c.item_id.desc(),
        )

    # -----------------------------------------------------------------------
    # Unified Count, Paginated Preview Fetch & Batched Export Fetch
    # -----------------------------------------------------------------------

    @classmethod
    def _resolve_row_statement(cls, ctx: ResolvedReportContext):
        if ctx.report_type == ReportType.REKAP_ASPIRASI:
            return cls._build_rekap_aspirasi_row_stmt(ctx)
        if ctx.report_type in (ReportType.REKAP_KASUS, ReportType.KINERJA_SLA):
            return cls._build_case_row_stmt(ctx)
        if ctx.report_type == ReportType.PEMETAAN_ISU:
            return cls._build_pemetaan_isu_row_stmt(ctx)
        return cls._build_aktivitas_advokasi_row_stmt(ctx)

    @classmethod
    async def fetch_table_page(
        cls,
        session: AsyncSession,
        ctx: ResolvedReportContext,
        *,
        page: int,
        limit: int,
    ) -> Tuple[List[Dict[str, Any]], int]:
        base_stmt = cls._resolve_row_statement(ctx)
        count_stmt = select(func.count()).select_from(base_stmt.order_by(None).subquery())
        total_items = int((await session.execute(count_stmt)).scalar_one() or 0)
        if total_items == 0:
            return [], 0

        offset = (page - 1) * limit
        rows = (await session.execute(base_stmt.offset(offset).limit(limit))).mappings().all()
        return [dict(r) for r in rows], total_items

    @classmethod
    async def count_export_rows(
        cls,
        session: AsyncSession,
        ctx: ResolvedReportContext,
    ) -> int:
        base_stmt = cls._resolve_row_statement(ctx)
        count_stmt = select(func.count()).select_from(base_stmt.order_by(None).subquery())
        return int((await session.execute(count_stmt)).scalar_one() or 0)

    @classmethod
    async def iter_export_rows_batched(
        cls,
        session: AsyncSession,
        ctx: ResolvedReportContext,
        *,
        batch_size: int,
    ) -> AsyncIterator[List[Dict[str, Any]]]:
        """Fetch table rows in bounded SQL batches over the active AsyncSession."""
        base_stmt = cls._resolve_row_statement(ctx)
        offset = 0
        while True:
            chunk = (
                await session.execute(base_stmt.offset(offset).limit(batch_size))
            ).mappings().all()
            if not chunk:
                break
            yield [dict(r) for r in chunk]
            if len(chunk) < batch_size:
                break
            offset += batch_size

    # -----------------------------------------------------------------------
    # Export Audit History (`riwayat_ekspor`)
    # -----------------------------------------------------------------------

    @staticmethod
    async def create_export_record(
        session: AsyncSession,
        *,
        nomor_dokumen: str,
        pengguna_id: int,
        jenis_laporan: str,
        export_format: FormatEkspor,
        mode_privasi: ModePrivasiEkspor,
        label_periode: str,
        preset_periode: str,
        tanggal_mulai,
        tanggal_selesai,
        ringkasan_filter: Optional[str],
        jumlah_record: int,
        nama_file: str,
        storage_key: Optional[str],
        expires_at: Optional[datetime],
        status_ekspor: StatusEkspor,
    ) -> RiwayatEkspor:
        record = RiwayatEkspor(
            nomor_dokumen=nomor_dokumen,
            pengguna_id=pengguna_id,
            jenis_laporan=jenis_laporan,
            format=export_format,
            mode_privasi=mode_privasi,
            label_periode=label_periode,
            preset_periode=preset_periode,
            tanggal_mulai=tanggal_mulai,
            tanggal_selesai=tanggal_selesai,
            ringkasan_filter=ringkasan_filter,
            jumlah_record=jumlah_record,
            nama_file=nama_file,
            storage_key=storage_key,
            expires_at=expires_at,
            status=status_ekspor,
        )
        session.add(record)
        await session.flush()
        return record

    @staticmethod
    async def get_export_record_by_id(
        session: AsyncSession,
        export_id: int,
    ) -> Optional[Tuple[RiwayatEkspor, Optional[str]]]:
        stmt = (
            select(RiwayatEkspor, Pengguna.nama.label("actor_nama"))
            .outerjoin(Pengguna, RiwayatEkspor.pengguna_id == Pengguna.id)
            .where(RiwayatEkspor.id == export_id)
        )
        row = (await session.execute(stmt)).first()
        if row is None:
            return None
        return row[0], row[1]

    @staticmethod
    async def list_export_history(
        session: AsyncSession,
        *,
        search: Optional[str],
        jenis_laporan: Optional[str],
        preset_periode: Optional[str],
        export_format: Optional[FormatEkspor],
        status_ekspor: Optional[StatusEkspor],
        page: int,
        limit: int,
    ) -> Tuple[List[Tuple[RiwayatEkspor, Optional[str]]], int]:
        conds: list[Any] = []
        if search and search.strip():
            term = f"%{search.strip()}%"
            conds.append(
                or_(
                    RiwayatEkspor.nomor_dokumen.ilike(term),
                    RiwayatEkspor.nama_file.ilike(term),
                    RiwayatEkspor.label_periode.ilike(term),
                    RiwayatEkspor.ringkasan_filter.ilike(term),
                )
            )
        if jenis_laporan is not None:
            conds.append(RiwayatEkspor.jenis_laporan == jenis_laporan)
        if preset_periode is not None:
            conds.append(RiwayatEkspor.preset_periode == preset_periode)
        if export_format is not None:
            conds.append(RiwayatEkspor.format == export_format)
        if status_ekspor is not None:
            conds.append(RiwayatEkspor.status == status_ekspor)

        total_items = int(
            (
                await session.execute(
                    select(func.count(RiwayatEkspor.id)).where(*conds)
                )
            ).scalar_one()
            or 0
        )
        if total_items == 0:
            return [], 0

        stmt = (
            select(RiwayatEkspor, Pengguna.nama.label("actor_nama"))
            .outerjoin(Pengguna, RiwayatEkspor.pengguna_id == Pengguna.id)
            .where(*conds)
            .order_by(RiwayatEkspor.created_at.desc(), RiwayatEkspor.id.desc())
            .offset((page - 1) * limit)
            .limit(limit)
        )
        rows = [(r[0], r[1]) for r in (await session.execute(stmt)).all()]
        return rows, total_items
