from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import and_, case, func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.modules.aspirations.models import (
    Aspirasi,
    Kategori,
    Lampiran,
    StatusAspirasi,
    StatusVerifikasi,
    SurveiKepuasan,
)
from app.modules.master.models import Fakultas, LokasiKejadian, ProgramStudi
from app.modules.workflow.models import RiwayatStatus


def _naive_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def _build_public_status_filter_clause(status_publik: str):
    """Map canonical public status label strictly to SQL filter matching map_public_status_and_progress."""
    if status_publik == "Ditolak":
        return or_(
            Aspirasi.status == StatusAspirasi.DITOLAK,
            Aspirasi.status_verifikasi == StatusVerifikasi.DITOLAK,
        )
    if status_publik == "Selesai":
        return and_(
            Aspirasi.status == StatusAspirasi.SELESAI,
            Aspirasi.status_verifikasi != StatusVerifikasi.DITOLAK,
        )
    if status_publik == "Menunggu Tindak Lanjut":
        return and_(
            Aspirasi.status == StatusAspirasi.MENUNGGU_TANGGAPAN,
            Aspirasi.status_verifikasi != StatusVerifikasi.DITOLAK,
        )
    if status_publik == "Dalam Penanganan":
        return and_(
            Aspirasi.status.in_((StatusAspirasi.DITINJAU, StatusAspirasi.DITINDAKLANJUTI)),
            Aspirasi.status_verifikasi != StatusVerifikasi.DITOLAK,
        )
    if status_publik == "Diverifikasi":
        return and_(
            Aspirasi.status == StatusAspirasi.DITERIMA,
            Aspirasi.status_verifikasi == StatusVerifikasi.DITERIMA,
        )
    # Default: "Menunggu Verifikasi"
    return and_(
        Aspirasi.status == StatusAspirasi.DITERIMA,
        Aspirasi.status_verifikasi.in_(
            (StatusVerifikasi.MENUNGGU_VERIFIKASI, StatusVerifikasi.BUTUH_INFO)
        ),
    )


def _escape_like_pattern(raw: str) -> str:
    escaped = raw.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


class CategoryRepository:
    """Data access helpers for aspiration category master metadata."""

    @staticmethod
    async def list_active(session: AsyncSession) -> List[Kategori]:
        """Return all active, non-soft-deleted categories ordered deterministically by ID."""
        stmt = (
            select(Kategori)
            .where(
                Kategori.is_active.is_(True),
                Kategori.deleted_at.is_(None),
            )
            .order_by(Kategori.id.asc())
        )
        return list((await session.execute(stmt)).scalars().all())


class MasterLookupRepository:
    """Read-only lookup helpers for active master data referenced during aspiration submission."""

    @staticmethod
    async def get_active_fakultas(session: AsyncSession, fakultas_id: int) -> Optional[Fakultas]:
        stmt = select(Fakultas).where(
            Fakultas.id == fakultas_id,
            Fakultas.is_active.is_(True),
            Fakultas.deleted_at.is_(None),
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    @staticmethod
    async def get_active_program_studi(
        session: AsyncSession,
        program_studi_id: int,
    ) -> Optional[ProgramStudi]:
        stmt = select(ProgramStudi).where(
            ProgramStudi.id == program_studi_id,
            ProgramStudi.is_active.is_(True),
            ProgramStudi.deleted_at.is_(None),
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    @staticmethod
    async def get_active_lokasi(session: AsyncSession, lokasi_id: int) -> Optional[LokasiKejadian]:
        stmt = select(LokasiKejadian).where(
            LokasiKejadian.id == lokasi_id,
            LokasiKejadian.is_active.is_(True),
            LokasiKejadian.deleted_at.is_(None),
        )
        return (await session.execute(stmt)).scalar_one_or_none()


class AspirationRepository:
    """Transactional data access helpers for aspiration creation, tracking, and account history."""

    @staticmethod
    async def create_aspiration_bundle(
        session: AsyncSession,
        *,
        aspiration: Aspirasi,
        initial_history: RiwayatStatus,
        attachment: Optional[Lampiran] = None,
    ) -> Aspirasi:
        """Persist Aspiration, initial public RiwayatStatus, and optional Lampiran atomically."""
        session.add(aspiration)
        await session.flush()

        initial_history.aspirasi_id = aspiration.id
        session.add(initial_history)

        if attachment is not None:
            attachment.aspirasi_id = aspiration.id
            session.add(attachment)

        await session.flush()
        return aspiration

    @staticmethod
    async def get_by_ticket_for_tracking(
        session: AsyncSession,
        kode_pelacakan: str,
    ) -> Optional[Aspirasi]:
        """Fetch non-deleted aspiration with category, timeline, and survey by unique ticket."""
        stmt = (
            select(Aspirasi)
            .options(
                selectinload(Aspirasi.kategori),
                selectinload(Aspirasi.riwayat_status),
                selectinload(Aspirasi.survei_kepuasan),
            )
            .where(
                Aspirasi.kode_pelacakan == kode_pelacakan,
                Aspirasi.deleted_at.is_(None),
            )
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    @staticmethod
    async def list_published_public(
        session: AsyncSession,
        *,
        page: int,
        limit: int,
        search: Optional[str] = None,
        status_publik: Optional[str] = None,
        category_id: Optional[int] = None,
        year: Optional[int] = None,
    ) -> tuple[List[Aspirasi], int]:
        """List strictly published (`is_publik=True`), non-deleted aspirations with safe filters."""
        conditions: list[Any] = [
            Aspirasi.is_publik.is_(True),
            Aspirasi.deleted_at.is_(None),
        ]
        if search:
            # Restrict public search strictly to ticket code and public title (zero PII/unit_tujuan/isi oracle)
            pattern = _escape_like_pattern(search)
            conditions.append(
                or_(
                    Aspirasi.kode_pelacakan.ilike(pattern, escape="\\"),
                    Aspirasi.judul.ilike(pattern, escape="\\"),
                )
            )
        if status_publik:
            conditions.append(_build_public_status_filter_clause(status_publik))
        if category_id is not None:
            conditions.append(Aspirasi.kategori_id == category_id)
        if year is not None:
            year_start = datetime(year, 1, 1)
            year_end = datetime(year + 1, 1, 1)
            conditions.append(Aspirasi.created_at >= year_start)
            conditions.append(Aspirasi.created_at < year_end)

        count_stmt = select(func.count(Aspirasi.id)).where(*conditions)
        total_items = int((await session.execute(count_stmt)).scalar_one() or 0)

        items_stmt = (
            select(Aspirasi)
            .options(
                selectinload(Aspirasi.kategori),
                selectinload(Aspirasi.riwayat_status),
            )
            .where(*conditions)
            .order_by(Aspirasi.created_at.desc(), Aspirasi.id.desc())
            .offset((page - 1) * limit)
            .limit(limit)
        )
        items = list((await session.execute(items_stmt)).scalars().all())
        return items, total_items

    @staticmethod
    async def list_by_reporter(
        session: AsyncSession,
        *,
        reporter_id: int,
        page: int,
        limit: int,
    ) -> tuple[List[Aspirasi], int]:
        """List all non-deleted aspirations permanently linked to `reporter_id` (incl. own anonymous)."""
        conditions = [
            Aspirasi.pelapor_id == reporter_id,
            Aspirasi.deleted_at.is_(None),
        ]
        count_stmt = select(func.count(Aspirasi.id)).where(*conditions)
        total_items = int((await session.execute(count_stmt)).scalar_one() or 0)

        items_stmt = (
            select(Aspirasi)
            .options(
                selectinload(Aspirasi.kategori),
                selectinload(Aspirasi.lampiran),
            )
            .where(*conditions)
            .order_by(Aspirasi.created_at.desc(), Aspirasi.id.desc())
            .offset((page - 1) * limit)
            .limit(limit)
        )
        items = list((await session.execute(items_stmt)).scalars().all())
        return items, total_items

    @staticmethod
    async def get_by_id_for_reporter(
        session: AsyncSession,
        *,
        aspiration_id: int,
        reporter_id: int,
    ) -> Optional[Aspirasi]:
        """Fetch a single non-deleted aspiration strictly owned by `reporter_id`."""
        stmt = (
            select(Aspirasi)
            .options(
                selectinload(Aspirasi.kategori),
                selectinload(Aspirasi.lokasi),
                selectinload(Aspirasi.lampiran),
                selectinload(Aspirasi.riwayat_status),
                selectinload(Aspirasi.survei_kepuasan),
            )
            .where(
                Aspirasi.id == aspiration_id,
                Aspirasi.pelapor_id == reporter_id,
                Aspirasi.deleted_at.is_(None),
            )
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    @staticmethod
    async def create_survey_record(
        session: AsyncSession,
        *,
        aspirasi_id: int,
        skor_bintang: int,
        ulasan: Optional[str],
    ) -> SurveiKepuasan:
        """Persist one satisfaction survey row for a completed aspiration."""
        survey = SurveiKepuasan(
            aspirasi_id=aspirasi_id,
            skor_bintang=skor_bintang,
            ulasan=ulasan,
        )
        session.add(survey)
        await session.flush()
        await session.refresh(survey)
        return survey

    @staticmethod
    async def get_public_statistics(
        session: AsyncSession,
        *,
        period_start_utc: Optional[datetime],
        period_end_utc: Optional[datetime],
        trend_start_utc: datetime,
        trend_end_utc: datetime,
    ) -> Dict[str, Any]:
        """Compute strictly aggregate, PII-free public transparency statistics in MySQL 8."""
        base_conditions: list[Any] = [Aspirasi.deleted_at.is_(None)]
        start_naive = _naive_utc(period_start_utc)
        end_naive = _naive_utc(period_end_utc)
        if start_naive is not None:
            base_conditions.append(Aspirasi.created_at >= start_naive)
        if end_naive is not None:
            base_conditions.append(Aspirasi.created_at <= end_naive)

        # Public status bucket aligned strictly with privacy.map_public_status_and_progress()
        public_status_expr = case(
            (
                or_(
                    Aspirasi.status == StatusAspirasi.DITOLAK,
                    Aspirasi.status_verifikasi == StatusVerifikasi.DITOLAK,
                ),
                "Ditolak",
            ),
            (Aspirasi.status == StatusAspirasi.SELESAI, "Selesai"),
            (Aspirasi.status == StatusAspirasi.MENUNGGU_TANGGAPAN, "Menunggu Tindak Lanjut"),
            (
                or_(
                    Aspirasi.status_verifikasi == StatusVerifikasi.DITERUSKAN_KASUS,
                    Aspirasi.status.in_((StatusAspirasi.DITINJAU, StatusAspirasi.DITINDAKLANJUTI)),
                ),
                "Dalam Penanganan",
            ),
            (Aspirasi.status_verifikasi == StatusVerifikasi.DITERIMA, "Diverifikasi"),
            else_="Menunggu Verifikasi",
        ).label("status_publik")

        status_stmt = (
            select(
                public_status_expr,
                func.count(Aspirasi.id).label("total"),
            )
            .where(*base_conditions)
            .group_by(public_status_expr)
        )
        status_rows = [dict(r) for r in (await session.execute(status_stmt)).mappings().all()]

        # Average resolution duration in days for Selesai rows only
        res_stmt = select(
            func.avg(
                func.timestampdiff(text("SECOND"), Aspirasi.created_at, Aspirasi.selesai_pada) / 86400.0
            ).label("avg_days")
        ).where(
            *base_conditions,
            Aspirasi.status == StatusAspirasi.SELESAI,
            Aspirasi.selesai_pada.is_not(None),
        )
        avg_days_raw = (await session.execute(res_stmt)).scalar_one_or_none()
        avg_days = round(float(avg_days_raw), 2) if avg_days_raw is not None else None

        # Satisfaction survey aggregate joined strictly on active period aspirations
        survey_stmt = (
            select(
                func.count(SurveiKepuasan.id).label("cnt"),
                func.avg(SurveiKepuasan.skor_bintang).label("avg_score"),
            )
            .join(Aspirasi, SurveiKepuasan.aspirasi_id == Aspirasi.id)
            .where(
                SurveiKepuasan.deleted_at.is_(None),
                *base_conditions,
            )
        )
        survey_row = (await session.execute(survey_stmt)).mappings().one()
        survey_count = int(survey_row["cnt"] or 0)
        survey_avg = (
            round(float(survey_row["avg_score"]), 2)
            if (survey_count > 0 and survey_row["avg_score"] is not None)
            else None
        )

        # Category distribution
        cat_name_expr = func.coalesce(Kategori.nama, "Belum Dikategorikan").label("kategori_nama")
        cat_stmt = (
            select(
                Aspirasi.kategori_id.label("kategori_id"),
                cat_name_expr,
                func.count(Aspirasi.id).label("total"),
                func.coalesce(
                    func.sum(case((Aspirasi.status == StatusAspirasi.SELESAI, 1), else_=0)),
                    0,
                ).label("selesai"),
            )
            .select_from(Aspirasi)
            .outerjoin(Kategori, Aspirasi.kategori_id == Kategori.id)
            .where(*base_conditions)
            .group_by(Aspirasi.kategori_id, cat_name_expr)
            .order_by(func.count(Aspirasi.id).desc(), cat_name_expr.asc())
        )
        cat_rows = [dict(r) for r in (await session.execute(cat_stmt)).mappings().all()]

        # Location distribution: ONLY registered building name or generic bucket (NEVER raw lokasi_lainnya text)
        loc_label_expr = case(
            (
                Aspirasi.lokasi_id.is_not(None),
                func.coalesce(LokasiKejadian.nama_gedung, "Lokasi Terdaftar"),
            ),
            (Aspirasi.lokasi_lainnya.is_not(None), "Lokasi Lainnya"),
            else_="Tidak Mencantumkan Lokasi",
        ).label("lokasi_label")
        loc_stmt = (
            select(
                loc_label_expr,
                func.count(Aspirasi.id).label("total"),
            )
            .select_from(Aspirasi)
            .outerjoin(LokasiKejadian, Aspirasi.lokasi_id == LokasiKejadian.id)
            .where(*base_conditions)
            .group_by(loc_label_expr)
            .order_by(func.count(Aspirasi.id).desc(), loc_label_expr.asc())
        )
        loc_rows = [dict(r) for r in (await session.execute(loc_stmt)).mappings().all()]

        # Monthly trends in UTC
        t_start = _naive_utc(trend_start_utc)
        t_end = _naive_utc(trend_end_utc)
        ym_in = func.date_format(Aspirasi.created_at, "%Y-%m")
        inflow_stmt = (
            select(ym_in.label("ym"), func.count(Aspirasi.id).label("cnt"))
            .where(
                Aspirasi.deleted_at.is_(None),
                Aspirasi.created_at >= t_start,
                Aspirasi.created_at <= t_end,
            )
            .group_by(ym_in)
        )
        inflow_map = {
            str(r["ym"]): int(r["cnt"] or 0)
            for r in (await session.execute(inflow_stmt)).mappings().all()
            if r["ym"] is not None
        }

        ym_done = func.date_format(Aspirasi.selesai_pada, "%Y-%m")
        done_stmt = (
            select(ym_done.label("ym"), func.count(Aspirasi.id).label("cnt"))
            .where(
                Aspirasi.deleted_at.is_(None),
                Aspirasi.status == StatusAspirasi.SELESAI,
                Aspirasi.selesai_pada.is_not(None),
                Aspirasi.selesai_pada >= t_start,
                Aspirasi.selesai_pada <= t_end,
            )
            .group_by(ym_done)
        )
        done_map = {
            str(r["ym"]): int(r["cnt"] or 0)
            for r in (await session.execute(done_stmt)).mappings().all()
            if r["ym"] is not None
        }

        return {
            "status_rows": status_rows,
            "avg_days": avg_days,
            "survey_count": survey_count,
            "survey_avg": survey_avg,
            "category_rows": cat_rows,
            "location_rows": loc_rows,
            "inflow_map": inflow_map,
            "done_map": done_map,
        }
