"""Async SQLAlchemy aggregation repository for Dashboard Summary & Team metrics."""

from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import and_, case, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.modules.advocacy.models import AgendaParlemen, StatusAgendaParlemen
from app.modules.aspirations.models import (
    Aspirasi,
    Kategori,
    StatusAspirasi,
    StatusVerifikasi,
    SurveiKepuasan,
    UrgensiAspirasi,
)
from app.modules.classification.models import (
    PrediksiML,
    RiwayatValidasiKlasifikasi,
    StatusInferensiML,
    StatusValidasiML,
)
from app.modules.master.models import UnitTujuan
from app.modules.master.query_helpers import (
    build_target_unit_condition,
    build_target_unit_grouping,
)
from app.modules.rbac.constants import is_commission_in_mvp_scope
from app.modules.users.models import Pengguna, PeranPengguna, ProfilPengurus
from app.modules.workflow.models import RiwayatPenugasan, RiwayatStatus
from app.modules.workflow.transitions import ACTIVE_CASE_STATUSES


def _naive_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt
    return dt.astimezone(timezone.utc).replace(tzinfo=None)


class DashboardRepository:
    """Read-only SQL aggregation queries for `/api/v1/dashboard/summary` and `/team`."""

    @staticmethod
    def _case_identity_conditions() -> Tuple[Any, ...]:
        return (
            Aspirasi.status_verifikasi == StatusVerifikasi.DITERUSKAN_KASUS,
            Aspirasi.nomor_kasus.is_not(None),
        )

    @staticmethod
    def _is_case_expression() -> Any:
        return and_(
            Aspirasi.status_verifikasi == StatusVerifikasi.DITERUSKAN_KASUS,
            Aspirasi.nomor_kasus.is_not(None),
        )

    @staticmethod
    def _sla_breach_expression(current_utc_naive: datetime) -> Any:
        return and_(
            Aspirasi.tenggat_sla.is_not(None),
            or_(
                and_(
                    Aspirasi.status != StatusAspirasi.SELESAI,
                    Aspirasi.tenggat_sla < current_utc_naive,
                ),
                and_(
                    Aspirasi.status == StatusAspirasi.SELESAI,
                    Aspirasi.selesai_pada.is_not(None),
                    Aspirasi.selesai_pada > Aspirasi.tenggat_sla,
                ),
            ),
        )

    @staticmethod
    def _active_sla_breach_expression(current_utc_naive: datetime) -> Any:
        return and_(
            Aspirasi.tenggat_sla.is_not(None),
            Aspirasi.status != StatusAspirasi.SELESAI,
            Aspirasi.tenggat_sla < current_utc_naive,
        )

    @staticmethod
    def _build_dimension_conditions(
        *,
        kategori_id: Optional[int] = None,
        urgensi: Optional[UrgensiAspirasi] = None,
        unit_tujuan: Optional[Any] = None,
        status: Optional[StatusAspirasi] = None,
    ) -> list[Any]:
        conditions: list[Any] = [Aspirasi.deleted_at.is_(None)]
        if kategori_id is not None:
            conditions.append(Aspirasi.kategori_id == kategori_id)
        if urgensi is not None:
            conditions.append(Aspirasi.urgensi == urgensi)
        if unit_tujuan is not None:
            unit_cond = build_target_unit_condition(
                Aspirasi.unit_tujuan_id,
                Aspirasi.unit_tujuan,
                unit_tujuan,
            )
            if unit_cond is not None:
                conditions.append(unit_cond)
        if status is not None:
            conditions.append(Aspirasi.status == status)
        return conditions

    @classmethod
    def _build_period_conditions(
        cls,
        *,
        period_start: Optional[datetime],
        period_end: Optional[datetime],
        kategori_id: Optional[int] = None,
        urgensi: Optional[UrgensiAspirasi] = None,
        unit_tujuan: Optional[str] = None,
        status: Optional[StatusAspirasi] = None,
    ) -> list[Any]:
        conditions = cls._build_dimension_conditions(
            kategori_id=kategori_id,
            urgensi=urgensi,
            unit_tujuan=unit_tujuan,
            status=status,
        )
        if period_start is not None:
            conditions.append(Aspirasi.created_at >= _naive_utc(period_start))
        if period_end is not None:
            conditions.append(Aspirasi.created_at <= _naive_utc(period_end))
        return conditions

    @classmethod
    async def get_summary_core_aggregates(
        cls,
        session: AsyncSession,
        *,
        now_utc: datetime,
        period_start: Optional[datetime],
        period_end: Optional[datetime],
        kategori_id: Optional[int],
        urgensi: Optional[UrgensiAspirasi],
        unit_tujuan: Optional[str],
        status: Optional[StatusAspirasi],
    ) -> Dict[str, Any]:
        dim_conditions = cls._build_dimension_conditions(
            kategori_id=kategori_id,
            urgensi=urgensi,
            unit_tujuan=unit_tujuan,
            status=status,
        )
        period_conditions = cls._build_period_conditions(
            period_start=period_start,
            period_end=period_end,
            kategori_id=kategori_id,
            urgensi=urgensi,
            unit_tujuan=unit_tujuan,
            status=status,
        )

        # Total aspirations matching dimension filters (all-time baseline when period != all)
        total_all_time = int(
            (await session.execute(select(func.count(Aspirasi.id)).where(*dim_conditions))).scalar_one()
            or 0
        )

        current_utc = _naive_utc(now_utc)
        is_case = cls._is_case_expression()
        sla_breach = cls._sla_breach_expression(current_utc)
        active_sla_breach = cls._active_sla_breach_expression(current_utc)

        stmt = select(
            func.count(Aspirasi.id).label("aspirasi_masuk_periode"),
            func.coalesce(
                func.sum(
                    case(
                        (Aspirasi.status_verifikasi == StatusVerifikasi.MENUNGGU_VERIFIKASI, 1),
                        else_=0,
                    )
                ),
                0,
            ).label("menunggu_verifikasi"),
            func.coalesce(
                func.sum(
                    case((Aspirasi.status_verifikasi == StatusVerifikasi.BUTUH_INFO, 1), else_=0)
                ),
                0,
            ).label("butuh_info"),
            func.coalesce(
                func.sum(
                    case((Aspirasi.status_verifikasi == StatusVerifikasi.DITERIMA, 1), else_=0)
                ),
                0,
            ).label("diterima_non_kasus"),
            func.coalesce(
                func.sum(
                    case((Aspirasi.status_verifikasi == StatusVerifikasi.DITOLAK, 1), else_=0)
                ),
                0,
            ).label("ditolak"),
            func.coalesce(func.sum(case((is_case, 1), else_=0)), 0).label("total_kasus"),
            func.coalesce(
                func.sum(
                    case(
                        (and_(is_case, Aspirasi.status.in_(ACTIVE_CASE_STATUSES)), 1),
                        else_=0,
                    )
                ),
                0,
            ).label("kasus_aktif"),
            func.coalesce(
                func.sum(
                    case((and_(is_case, Aspirasi.status == StatusAspirasi.DITINJAU), 1), else_=0)
                ),
                0,
            ).label("kasus_ditinjau"),
            func.coalesce(
                func.sum(
                    case(
                        (and_(is_case, Aspirasi.status == StatusAspirasi.DITINDAKLANJUTI), 1),
                        else_=0,
                    )
                ),
                0,
            ).label("kasus_ditindaklanjuti"),
            func.coalesce(
                func.sum(
                    case(
                        (and_(is_case, Aspirasi.status == StatusAspirasi.MENUNGGU_TANGGAPAN), 1),
                        else_=0,
                    )
                ),
                0,
            ).label("kasus_menunggu_tanggapan"),
            func.coalesce(
                func.sum(
                    case((and_(is_case, Aspirasi.status == StatusAspirasi.SELESAI), 1), else_=0)
                ),
                0,
            ).label("kasus_selesai"),
            func.coalesce(
                func.sum(case((and_(is_case, sla_breach), 1), else_=0)),
                0,
            ).label("kasus_terlambat"),
            func.coalesce(
                func.sum(case((and_(is_case, active_sla_breach), 1), else_=0)),
                0,
            ).label("kasus_terlambat_aktif"),
            func.coalesce(
                func.sum(case((and_(is_case, Aspirasi.dieskalasi.is_(True)), 1), else_=0)),
                0,
            ).label("escalated_cases_count"),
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
            ).label("fast_response_hours"),
            func.avg(
                case(
                    (
                        and_(
                            is_case,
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
        ).where(*period_conditions)

        row = (await session.execute(stmt)).mappings().one()
        return {
            "total_aspirasi": total_all_time,
            **dict(row),
        }

    @classmethod
    async def get_survey_aggregate(
        cls,
        session: AsyncSession,
        *,
        period_start: Optional[datetime],
        period_end: Optional[datetime],
        kategori_id: Optional[int],
        urgensi: Optional[UrgensiAspirasi],
        unit_tujuan: Optional[str],
        status: Optional[StatusAspirasi],
    ) -> Tuple[int, Optional[float]]:
        period_conditions = cls._build_period_conditions(
            period_start=period_start,
            period_end=period_end,
            kategori_id=kategori_id,
            urgensi=urgensi,
            unit_tujuan=unit_tujuan,
            status=status,
        )
        stmt = (
            select(
                func.count(SurveiKepuasan.id).label("cnt"),
                func.avg(SurveiKepuasan.skor_bintang).label("avg_score"),
            )
            .join(Aspirasi, SurveiKepuasan.aspirasi_id == Aspirasi.id)
            .where(
                SurveiKepuasan.deleted_at.is_(None),
                *period_conditions,
            )
        )
        row = (await session.execute(stmt)).mappings().one()
        cnt = int(row["cnt"] or 0)
        avg_val = round(float(row["avg_score"]), 2) if (cnt > 0 and row["avg_score"] is not None) else None
        return cnt, avg_val

    @classmethod
    async def get_distributions(
        cls,
        session: AsyncSession,
        *,
        period_start: Optional[datetime],
        period_end: Optional[datetime],
        kategori_id: Optional[int],
        urgensi: Optional[UrgensiAspirasi],
        unit_tujuan: Optional[str],
        status: Optional[StatusAspirasi],
    ) -> Dict[str, list[dict[str, Any]]]:
        conditions = cls._build_period_conditions(
            period_start=period_start,
            period_end=period_end,
            kategori_id=kategori_id,
            urgensi=urgensi,
            unit_tujuan=unit_tujuan,
            status=status,
        )
        is_case = cls._is_case_expression()
        case_sum = func.coalesce(func.sum(case((is_case, 1), else_=0)), 0).label("jumlah_kasus")

        # 1. Category distribution (SQL GROUP BY)
        cat_stmt = (
            select(
                Aspirasi.kategori_id.label("kategori_id"),
                func.coalesce(Kategori.nama, "Belum Dikategorikan").label("kategori_nama"),
                func.count(Aspirasi.id).label("jumlah_aspirasi"),
                case_sum,
            )
            .select_from(Aspirasi)
            .outerjoin(Kategori, Aspirasi.kategori_id == Kategori.id)
            .where(*conditions)
            .group_by(Aspirasi.kategori_id, Kategori.nama)
            .order_by(func.count(Aspirasi.id).desc(), Aspirasi.kategori_id.asc())
        )
        cat_rows = [dict(r) for r in (await session.execute(cat_stmt)).mappings().all()]

        # 2. Urgency distribution (SQL GROUP BY)
        urg_stmt = (
            select(
                Aspirasi.urgensi.label("urgensi"),
                func.count(Aspirasi.id).label("jumlah_aspirasi"),
                case_sum,
            )
            .where(*conditions)
            .group_by(Aspirasi.urgensi)
        )
        urg_rows = [dict(r) for r in (await session.execute(urg_stmt)).mappings().all()]

        # 3. Target unit distribution (SQL GROUP BY relational FK `unit_tujuan_id`)
        unit_label, unit_group_cols = build_target_unit_grouping(
            Aspirasi.unit_tujuan_id,
            Aspirasi.unit_tujuan,
        )
        unit_stmt = (
            select(
                unit_label.label("unit_tujuan"),
                func.count(Aspirasi.id).label("jumlah_aspirasi"),
                case_sum,
            )
            .select_from(Aspirasi)
            .outerjoin(UnitTujuan, Aspirasi.unit_tujuan_id == UnitTujuan.id)
            .where(*conditions)
            .group_by(*unit_group_cols)
            .order_by(func.count(Aspirasi.id).desc(), unit_label.asc())
        )
        unit_rows = [dict(r) for r in (await session.execute(unit_stmt)).mappings().all()]

        return {
            "categories": cat_rows,
            "urgencies": urg_rows,
            "target_units": unit_rows,
        }

    @classmethod
    async def get_monthly_trends(
        cls,
        session: AsyncSession,
        *,
        window_start_utc: datetime,
        window_end_utc: datetime,
        kategori_id: Optional[int],
        urgensi: Optional[UrgensiAspirasi],
        unit_tujuan: Optional[str],
        status: Optional[StatusAspirasi],
    ) -> Tuple[Dict[str, int], Dict[str, int]]:
        dim_conditions = cls._build_dimension_conditions(
            kategori_id=kategori_id,
            urgensi=urgensi,
            unit_tujuan=unit_tujuan,
            status=status,
        )
        start_naive = _naive_utc(window_start_utc)
        end_naive = _naive_utc(window_end_utc)

        ym_created = func.date_format(Aspirasi.created_at, "%Y-%m")
        created_stmt = (
            select(
                ym_created.label("ym"),
                func.count(Aspirasi.id).label("cnt"),
            )
            .where(
                *dim_conditions,
                Aspirasi.created_at >= start_naive,
                Aspirasi.created_at <= end_naive,
            )
            .group_by(ym_created)
        )
        intake_by_month = {
            str(r["ym"]): int(r["cnt"] or 0)
            for r in (await session.execute(created_stmt)).mappings().all()
            if r["ym"] is not None
        }

        ym_closed = func.date_format(Aspirasi.selesai_pada, "%Y-%m")
        closed_stmt = (
            select(
                ym_closed.label("ym"),
                func.count(Aspirasi.id).label("cnt"),
            )
            .where(
                *dim_conditions,
                *cls._case_identity_conditions(),
                Aspirasi.status == StatusAspirasi.SELESAI,
                Aspirasi.selesai_pada.is_not(None),
                Aspirasi.selesai_pada >= start_naive,
                Aspirasi.selesai_pada <= end_naive,
            )
            .group_by(ym_closed)
        )
        closed_by_month = {
            str(r["ym"]): int(r["cnt"] or 0)
            for r in (await session.execute(closed_stmt)).mappings().all()
            if r["ym"] is not None
        }
        return intake_by_month, closed_by_month

    @classmethod
    async def get_ml_summary(
        cls,
        session: AsyncSession,
        *,
        period_start: Optional[datetime],
        period_end: Optional[datetime],
        kategori_id: Optional[int],
        urgensi: Optional[UrgensiAspirasi],
        unit_tujuan: Optional[str],
        status: Optional[StatusAspirasi],
    ) -> Dict[str, int]:
        period_conditions = cls._build_period_conditions(
            period_start=period_start,
            period_end=period_end,
            kategori_id=kategori_id,
            urgensi=urgensi,
            unit_tujuan=unit_tujuan,
            status=status,
        )
        stmt = (
            select(
                func.count(PrediksiML.id).label("total_prediksi"),
                func.coalesce(
                    func.sum(
                        case((PrediksiML.status_inferensi == StatusInferensiML.BERHASIL, 1), else_=0)
                    ),
                    0,
                ).label("berhasil"),
                func.coalesce(
                    func.sum(
                        case((PrediksiML.status_inferensi == StatusInferensiML.GAGAL, 1), else_=0)
                    ),
                    0,
                ).label("gagal"),
                func.coalesce(
                    func.sum(
                        case((PrediksiML.status_validasi == StatusValidasiML.PENDING, 1), else_=0)
                    ),
                    0,
                ).label("pending_validasi"),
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
            .join(Aspirasi, PrediksiML.aspirasi_id == Aspirasi.id)
            .where(
                PrediksiML.deleted_at.is_(None),
                *period_conditions,
            )
        )
        row = (await session.execute(stmt)).mappings().one()
        return {k: int(v or 0) for k, v in row.items()}

    @classmethod
    async def get_ml_distributions(
        cls,
        session: AsyncSession,
        *,
        period_start: Optional[datetime],
        period_end: Optional[datetime],
        kategori_id: Optional[int],
        urgensi: Optional[UrgensiAspirasi],
        unit_tujuan: Optional[str],
        status: Optional[StatusAspirasi],
    ) -> Dict[str, list[dict[str, Any]]]:
        period_conditions = cls._build_period_conditions(
            period_start=period_start,
            period_end=period_end,
            kategori_id=kategori_id,
            urgensi=urgensi,
            unit_tujuan=unit_tujuan,
            status=status,
        )
        base_ml_conditions = [
            PrediksiML.deleted_at.is_(None),
            PrediksiML.status_inferensi == StatusInferensiML.BERHASIL,
            *period_conditions,
        ]

        cat_stmt = (
            select(
                PrediksiML.prediksi_kategori_id.label("kategori_id"),
                func.coalesce(Kategori.nama, "Belum Terpetakan").label("label"),
                func.count(PrediksiML.id).label("jumlah"),
            )
            .select_from(PrediksiML)
            .join(Aspirasi, PrediksiML.aspirasi_id == Aspirasi.id)
            .outerjoin(Kategori, PrediksiML.prediksi_kategori_id == Kategori.id)
            .where(*base_ml_conditions)
            .group_by(PrediksiML.prediksi_kategori_id, Kategori.nama)
            .order_by(func.count(PrediksiML.id).desc(), PrediksiML.prediksi_kategori_id.asc())
        )
        cat_rows = [dict(r) for r in (await session.execute(cat_stmt)).mappings().all()]

        urg_stmt = (
            select(
                PrediksiML.prediksi_urgensi.label("urgensi"),
                func.count(PrediksiML.id).label("jumlah"),
            )
            .select_from(PrediksiML)
            .join(Aspirasi, PrediksiML.aspirasi_id == Aspirasi.id)
            .where(*base_ml_conditions, PrediksiML.prediksi_urgensi.is_not(None))
            .group_by(PrediksiML.prediksi_urgensi)
        )
        urg_rows = [dict(r) for r in (await session.execute(urg_stmt)).mappings().all()]

        unit_label, unit_group_cols = build_target_unit_grouping(
            PrediksiML.prediksi_unit_tujuan_id,
            PrediksiML.prediksi_unit_tujuan,
        )
        unit_stmt = (
            select(
                unit_label.label("label"),
                func.count(PrediksiML.id).label("jumlah"),
            )
            .select_from(PrediksiML)
            .join(Aspirasi, PrediksiML.aspirasi_id == Aspirasi.id)
            .outerjoin(UnitTujuan, PrediksiML.prediksi_unit_tujuan_id == UnitTujuan.id)
            .where(
                *base_ml_conditions,
                or_(
                    PrediksiML.prediksi_unit_tujuan_id.is_not(None),
                    PrediksiML.prediksi_unit_tujuan.is_not(None),
                ),
            )
            .group_by(*unit_group_cols)
            .order_by(func.count(PrediksiML.id).desc(), unit_label.asc())
        )
        unit_rows = [dict(r) for r in (await session.execute(unit_stmt)).mappings().all()]

        return {
            "categories": cat_rows,
            "urgencies": urg_rows,
            "target_units": unit_rows,
        }

    @classmethod
    async def get_recent_ml_predictions(
        cls,
        session: AsyncSession,
        *,
        period_start: Optional[datetime],
        period_end: Optional[datetime],
        kategori_id: Optional[int],
        urgensi: Optional[UrgensiAspirasi],
        unit_tujuan: Optional[str],
        status: Optional[StatusAspirasi],
        limit: int = 5,
    ) -> List[PrediksiML]:
        period_conditions = cls._build_period_conditions(
            period_start=period_start,
            period_end=period_end,
            kategori_id=kategori_id,
            urgensi=urgensi,
            unit_tujuan=unit_tujuan,
            status=status,
        )
        stmt = (
            select(PrediksiML)
            .join(Aspirasi, PrediksiML.aspirasi_id == Aspirasi.id)
            .options(
                selectinload(PrediksiML.aspirasi).selectinload(Aspirasi.kategori),
                selectinload(PrediksiML.prediksi_kategori),
                selectinload(PrediksiML.prediksi_unit_tujuan_ref),
            )
            .where(
                PrediksiML.deleted_at.is_(None),
                *period_conditions,
            )
            .order_by(PrediksiML.created_at.desc(), PrediksiML.id.desc())
            .limit(limit)
        )
        return list((await session.execute(stmt)).scalars().all())

    @classmethod
    async def get_recent_ml_validations(
        cls,
        session: AsyncSession,
        *,
        period_start: Optional[datetime],
        period_end: Optional[datetime],
        kategori_id: Optional[int],
        urgensi: Optional[UrgensiAspirasi],
        unit_tujuan: Optional[str],
        status: Optional[StatusAspirasi],
        limit: int = 5,
    ) -> List[RiwayatValidasiKlasifikasi]:
        period_conditions = cls._build_period_conditions(
            period_start=period_start,
            period_end=period_end,
            kategori_id=kategori_id,
            urgensi=urgensi,
            unit_tujuan=unit_tujuan,
            status=status,
        )
        stmt = (
            select(RiwayatValidasiKlasifikasi)
            .join(Aspirasi, RiwayatValidasiKlasifikasi.aspirasi_id == Aspirasi.id)
            .options(
                selectinload(RiwayatValidasiKlasifikasi.aspirasi),
                selectinload(RiwayatValidasiKlasifikasi.pengguna),
                selectinload(RiwayatValidasiKlasifikasi.final_kategori),
            )
            .where(
                RiwayatValidasiKlasifikasi.deleted_at.is_(None),
                *period_conditions,
            )
            .order_by(
                RiwayatValidasiKlasifikasi.created_at.desc(),
                RiwayatValidasiKlasifikasi.id.desc(),
            )
            .limit(limit)
        )
        return list((await session.execute(stmt)).scalars().all())

    @classmethod
    async def get_top_attention_cases(
        cls,
        session: AsyncSession,
        *,
        now_utc: datetime,
        period_start: Optional[datetime],
        period_end: Optional[datetime],
        kategori_id: Optional[int],
        urgensi: Optional[UrgensiAspirasi],
        unit_tujuan: Optional[str],
        status: Optional[StatusAspirasi],
        limit: int = 5,
    ) -> List[Aspirasi]:
        current_utc = _naive_utc(now_utc)
        period_conditions = cls._build_period_conditions(
            period_start=period_start,
            period_end=period_end,
            kategori_id=kategori_id,
            urgensi=urgensi,
            unit_tujuan=unit_tujuan,
            status=status,
        )
        active_breach = cls._active_sla_breach_expression(current_utc)
        urgency_rank = case(
            (Aspirasi.urgensi == UrgensiAspirasi.KRITIS, 0),
            (Aspirasi.urgensi == UrgensiAspirasi.TINGGI, 1),
            (Aspirasi.urgensi == UrgensiAspirasi.SEDANG, 2),
            else_=3,
        )
        stmt = (
            select(Aspirasi)
            .options(
                selectinload(Aspirasi.kategori),
                selectinload(Aspirasi.penanggung_jawab),
            )
            .where(
                *period_conditions,
                *cls._case_identity_conditions(),
                Aspirasi.status.in_(ACTIVE_CASE_STATUSES),
            )
            .order_by(
                case((active_breach, 0), else_=1).asc(),
                urgency_rank.asc(),
                Aspirasi.dieskalasi.desc(),
                Aspirasi.tenggat_sla.asc(),
                Aspirasi.created_at.asc(),
            )
            .limit(limit)
        )
        return list((await session.execute(stmt)).scalars().all())

    @classmethod
    async def get_recent_activities(
        cls,
        session: AsyncSession,
        *,
        cases_only: bool = False,
        limit: int = 10,
    ) -> List[RiwayatStatus]:
        conditions: list[Any] = [
            RiwayatStatus.deleted_at.is_(None),
            Aspirasi.deleted_at.is_(None),
        ]
        if cases_only:
            conditions.extend(cls._case_identity_conditions())

        stmt = (
            select(RiwayatStatus)
            .join(Aspirasi, RiwayatStatus.aspirasi_id == Aspirasi.id)
            .options(
                selectinload(RiwayatStatus.aspirasi),
                selectinload(RiwayatStatus.pengguna),
            )
            .where(*conditions)
            .order_by(RiwayatStatus.created_at.desc(), RiwayatStatus.id.desc())
            .limit(limit)
        )
        return list((await session.execute(stmt)).scalars().all())

    @staticmethod
    async def get_upcoming_agendas(
        session: AsyncSession,
        *,
        today_utc: Optional[date] = None,
        limit: int = 5,
    ) -> List[AgendaParlemen]:
        active_today = today_utc or datetime.now(timezone.utc).date()
        stmt = (
            select(AgendaParlemen)
            .where(
                AgendaParlemen.deleted_at.is_(None),
                AgendaParlemen.status.in_(
                    (StatusAgendaParlemen.TERJADWAL, StatusAgendaParlemen.BERLANGSUNG)
                ),
                AgendaParlemen.tanggal >= active_today,
            )
            .order_by(AgendaParlemen.tanggal.asc(), AgendaParlemen.id.asc())
            .limit(limit)
        )
        return list((await session.execute(stmt)).scalars().all())

    # -----------------------------------------------------------------------
    # Team Aggregations (`/api/v1/dashboard/team`)
    # -----------------------------------------------------------------------

    @staticmethod
    async def get_active_commission_staff(session: AsyncSession) -> List[Pengguna]:
        stmt = (
            select(Pengguna)
            .options(selectinload(Pengguna.profil_pengurus))
            .where(
                Pengguna.deleted_at.is_(None),
                Pengguna.status_aktif.is_(True),
                Pengguna.peran.in_((PeranPengguna.KOORDINATOR, PeranPengguna.ANGGOTA)),
            )
            .order_by(Pengguna.peran.desc(), Pengguna.nama.asc(), Pengguna.id.asc())
        )
        rows = list((await session.execute(stmt)).scalars().all())
        scoped: List[Pengguna] = []
        for user in rows:
            profile = (
                user.profil_pengurus
                if (user.profil_pengurus is not None and user.profil_pengurus.deleted_at is None)
                else None
            )
            if profile is not None and not is_commission_in_mvp_scope(profile.komisi):
                continue
            scoped.append(user)
        return scoped

    @classmethod
    async def get_team_workload_aggregates(
        cls,
        session: AsyncSession,
        *,
        now_utc: datetime,
        period_start: Optional[datetime],
        period_end: Optional[datetime],
        kategori_id: Optional[int],
        urgensi: Optional[UrgensiAspirasi],
        unit_tujuan: Optional[str],
    ) -> Dict[str, Any]:
        current_utc = _naive_utc(now_utc)
        case_conds = cls._case_identity_conditions()
        dim_conds = cls._build_dimension_conditions(
            kategori_id=kategori_id,
            urgensi=urgensi,
            unit_tujuan=unit_tujuan,
        )
        period_conds = cls._build_period_conditions(
            period_start=period_start,
            period_end=period_end,
            kategori_id=kategori_id,
            urgensi=urgensi,
            unit_tujuan=unit_tujuan,
        )
        sla_breach = cls._sla_breach_expression(current_utc)
        active_sla_breach = cls._active_sla_breach_expression(current_utc)

        # 1. Active cross-period workload strictly for cases currently assigned to each PIC
        # Completed (`Selesai`) cases are NEVER counted as active.
        active_stmt = (
            select(
                Aspirasi.penanggung_jawab_id.label("pic_id"),
                func.count(Aspirasi.id).label("kasus_aktif"),
                func.coalesce(
                    func.sum(case((active_sla_breach, 1), else_=0)),
                    0,
                ).label("kasus_terlambat_aktif"),
            )
            .where(
                Aspirasi.deleted_at.is_(None),
                *case_conds,
                Aspirasi.penanggung_jawab_id.is_not(None),
                Aspirasi.status.in_(ACTIVE_CASE_STATUSES),
            )
            .group_by(Aspirasi.penanggung_jawab_id)
        )
        active_by_pic = {
            int(r["pic_id"]): {
                "kasus_aktif": int(r["kasus_aktif"] or 0),
                "kasus_terlambat_aktif": int(r["kasus_terlambat_aktif"] or 0),
            }
            for r in (await session.execute(active_stmt)).mappings().all()
        }

        # 2. Period-scoped performance stats per current active PIC (does NOT double-count historical PICs)
        perf_stmt = (
            select(
                Aspirasi.penanggung_jawab_id.label("pic_id"),
                func.count(Aspirasi.id).label("total_kasus_periode"),
                func.coalesce(
                    func.sum(case((Aspirasi.status == StatusAspirasi.SELESAI, 1), else_=0)),
                    0,
                ).label("kasus_selesai"),
                func.coalesce(
                    func.sum(case((sla_breach, 1), else_=0)),
                    0,
                ).label("kasus_terlambat"),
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
                ).label("kasus_prioritas_tinggi_kritis"),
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
            )
            .where(
                *period_conds,
                *case_conds,
                Aspirasi.penanggung_jawab_id.is_not(None),
            )
            .group_by(Aspirasi.penanggung_jawab_id)
        )
        perf_by_pic = {
            int(r["pic_id"]): dict(r)
            for r in (await session.execute(perf_stmt)).mappings().all()
        }

        # 3. Historical assignment trail count per member (tracked separately from active workload)
        hist_assign_stmt = (
            select(
                RiwayatPenugasan.pic_baru_id.label("pic_id"),
                func.count(RiwayatPenugasan.id).label("cnt"),
            )
            .join(Aspirasi, RiwayatPenugasan.aspirasi_id == Aspirasi.id)
            .where(
                RiwayatPenugasan.deleted_at.is_(None),
                Aspirasi.deleted_at.is_(None),
                *case_conds,
            )
            .group_by(RiwayatPenugasan.pic_baru_id)
        )
        hist_assign_by_pic = {
            int(r["pic_id"]): int(r["cnt"] or 0)
            for r in (await session.execute(hist_assign_stmt)).mappings().all()
        }

        # 4. Unassigned active operational cases count (respecting dimension filters)
        unassigned_stmt = select(func.count(Aspirasi.id)).where(
            *dim_conds,
            *case_conds,
            Aspirasi.penanggung_jawab_id.is_(None),
            Aspirasi.status.in_(ACTIVE_CASE_STATUSES),
        )
        unassigned_active_count = int(
            (await session.execute(unassigned_stmt)).scalar_one() or 0
        )

        # 5. Case progression by operational status (period-scoped)
        progress_stmt = (
            select(
                Aspirasi.status.label("status"),
                func.count(Aspirasi.id).label("jumlah"),
            )
            .where(*period_conds, *case_conds)
            .group_by(Aspirasi.status)
        )
        progress_rows = {
            r["status"].value if hasattr(r["status"], "value") else str(r["status"]): int(
                r["jumlah"] or 0
            )
            for r in (await session.execute(progress_stmt)).mappings().all()
        }

        # 6. Target unit distribution across operational cases (period-scoped)
        unit_label = func.coalesce(Aspirasi.unit_tujuan, "Belum Ditentukan").label("unit_tujuan")
        unit_stmt = (
            select(
                unit_label,
                func.count(Aspirasi.id).label("jumlah_kasus"),
            )
            .where(*period_conds, *case_conds)
            .group_by(unit_label)
            .order_by(func.count(Aspirasi.id).desc(), unit_label.asc())
        )
        unit_rows = [
            {
                "unit_tujuan": str(r["unit_tujuan"]),
                "jumlah_aspirasi": int(r["jumlah_kasus"] or 0),
                "jumlah_kasus": int(r["jumlah_kasus"] or 0),
            }
            for r in (await session.execute(unit_stmt)).mappings().all()
        ]

        return {
            "active_by_pic": active_by_pic,
            "perf_by_pic": perf_by_pic,
            "hist_assign_by_pic": hist_assign_by_pic,
            "unassigned_active_count": unassigned_active_count,
            "progress_by_status": progress_rows,
            "unit_distribution": unit_rows,
        }
