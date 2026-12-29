from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, load_only, selectinload

from app.modules.aspirations.models import (
    Aspirasi,
    Kategori,
    Lampiran,
    ModeIdentitas,
    StatusAspirasi,
    StatusVerifikasi,
    UrgensiAspirasi,
)
from app.modules.classification.models import PrediksiML, RiwayatValidasiKlasifikasi
from app.modules.master.query_helpers import build_target_unit_condition
from app.modules.users.models import Pengguna
from app.modules.workflow.models import RiwayatPenugasan, RiwayatStatus
from app.modules.workflow.transitions import ACTIVE_CASE_STATUSES


def _escape_like_pattern(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class WorkflowRepository:
    """Async SQLAlchemy repository for Commission I workflow, PIC assignments, and history."""

    SORT_MAP: Dict[str, Any] = {
        "id": Aspirasi.id,
        "created_at": Aspirasi.created_at,
        "updated_at": Aspirasi.updated_at,
        "tenggat_sla": Aspirasi.tenggat_sla,
        "urgensi": Aspirasi.urgensi,
        "status": Aspirasi.status,
    }

    @classmethod
    def _build_order_clauses(cls, sort_by: str, sort_order: str) -> list[Any]:
        col = cls.SORT_MAP[sort_by]
        primary = col.desc() if sort_order == "desc" else col.asc()
        if col is Aspirasi.id:
            return [primary]
        tie = Aspirasi.id.desc() if sort_order == "desc" else Aspirasi.id.asc()
        return [primary, tie]

    @staticmethod
    def _privacy_safe_search_condition(search: str) -> Any:
        """Prevent search oracle on anonymous rows (R-INT-01): never search anonymous PII/contacts."""
        pattern = f"%{_escape_like_pattern(search.strip().lower())}%"
        return or_(
            func.lower(Aspirasi.kode_pelacakan).like(pattern, escape="\\"),
            func.lower(Aspirasi.nomor_kasus).like(pattern, escape="\\"),
            func.lower(Aspirasi.judul).like(pattern, escape="\\"),
            func.lower(Aspirasi.isi).like(pattern, escape="\\"),
            and_(
                Aspirasi.mode_identitas == ModeIdentitas.TERIDENTIFIKASI,
                or_(
                    func.lower(Aspirasi.nama_pelapor).like(pattern, escape="\\"),
                    func.lower(Aspirasi.nim_pelapor).like(pattern, escape="\\"),
                ),
            ),
        )

    @staticmethod
    def _detail_load_options() -> tuple[Any, ...]:
        return (
            selectinload(Aspirasi.kategori),
            selectinload(Aspirasi.fakultas_ref),
            selectinload(Aspirasi.program_studi_ref),
            selectinload(Aspirasi.lokasi),
            selectinload(Aspirasi.diverifikasi_oleh),
            selectinload(Aspirasi.dipromosikan_oleh),
            selectinload(Aspirasi.penanggung_jawab),
            selectinload(Aspirasi.lampiran),
            selectinload(Aspirasi.riwayat_status).selectinload(RiwayatStatus.pengguna),
            selectinload(Aspirasi.riwayat_penugasan).selectinload(RiwayatPenugasan.pic_sebelumnya),
            selectinload(Aspirasi.riwayat_penugasan).selectinload(RiwayatPenugasan.pic_baru),
            selectinload(Aspirasi.riwayat_penugasan).selectinload(RiwayatPenugasan.ditugaskan_oleh),
            selectinload(Aspirasi.prediksi_ml_history).selectinload(PrediksiML.prediksi_kategori),
            selectinload(Aspirasi.prediksi_ml_history).selectinload(
                PrediksiML.prediksi_unit_tujuan_ref
            ),
            selectinload(Aspirasi.riwayat_validasi_klasifikasi).selectinload(
                RiwayatValidasiKlasifikasi.pengguna
            ),
            selectinload(Aspirasi.riwayat_validasi_klasifikasi).selectinload(
                RiwayatValidasiKlasifikasi.awal_kategori
            ),
            selectinload(Aspirasi.riwayat_validasi_klasifikasi).selectinload(
                RiwayatValidasiKlasifikasi.final_kategori
            ),
        )

    @classmethod
    async def list_aspirations(
        cls,
        session: AsyncSession,
        *,
        page: int,
        limit: int,
        cases_only: bool = False,
        search: Optional[str] = None,
        status_verifikasi: Optional[StatusVerifikasi] = None,
        status: Optional[StatusAspirasi] = None,
        urgensi: Optional[UrgensiAspirasi] = None,
        kategori_id: Optional[int] = None,
        unit_tujuan: Optional[Any] = None,
        date_from: Optional[datetime] = None,
        date_to: Optional[datetime] = None,
        sla_from: Optional[datetime] = None,
        sla_to: Optional[datetime] = None,
        overdue: Optional[bool] = None,
        now_utc: Optional[datetime] = None,
        is_publik: Optional[bool] = None,
        dieskalasi: Optional[bool] = None,
        penanggung_jawab_id: Optional[int] = None,
        unassigned_only: bool = False,
        sort_by: str = "created_at",
        sort_order: str = "desc",
    ) -> Tuple[List[Aspirasi], int]:
        conditions: list[Any] = [Aspirasi.deleted_at.is_(None)]

        if cases_only:
            conditions.append(Aspirasi.status_verifikasi == StatusVerifikasi.DITERUSKAN_KASUS)
            conditions.append(Aspirasi.nomor_kasus.is_not(None))

        if status_verifikasi is not None:
            conditions.append(Aspirasi.status_verifikasi == status_verifikasi)
        if status is not None:
            conditions.append(Aspirasi.status == status)
        if urgensi is not None:
            conditions.append(Aspirasi.urgensi == urgensi)
        if kategori_id is not None:
            conditions.append(Aspirasi.kategori_id == kategori_id)
        if unit_tujuan is not None:
            unit_cond = build_target_unit_condition(
                Aspirasi.unit_tujuan_id,
                Aspirasi.unit_tujuan,
                unit_tujuan,
            )
            if unit_cond is not None:
                conditions.append(unit_cond)
        if date_from is not None:
            conditions.append(Aspirasi.created_at >= date_from)
        if date_to is not None:
            conditions.append(Aspirasi.created_at <= date_to)
        if sla_from is not None:
            conditions.append(Aspirasi.tenggat_sla >= sla_from)
        if sla_to is not None:
            conditions.append(Aspirasi.tenggat_sla <= sla_to)
        if overdue is not None:
            current_utc = (
                (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc).replace(tzinfo=None)
            )
            if overdue:
                conditions.append(
                    and_(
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
                )
            else:
                conditions.append(
                    and_(
                        Aspirasi.tenggat_sla.is_not(None),
                        or_(
                            and_(
                                Aspirasi.status != StatusAspirasi.SELESAI,
                                Aspirasi.tenggat_sla >= current_utc,
                            ),
                            and_(
                                Aspirasi.status == StatusAspirasi.SELESAI,
                                or_(
                                    Aspirasi.selesai_pada.is_(None),
                                    Aspirasi.selesai_pada <= Aspirasi.tenggat_sla,
                                ),
                            ),
                        ),
                    )
                )
        if is_publik is not None:
            conditions.append(Aspirasi.is_publik.is_(is_publik))
        if dieskalasi is not None:
            conditions.append(Aspirasi.dieskalasi.is_(dieskalasi))
        if unassigned_only:
            conditions.append(Aspirasi.penanggung_jawab_id.is_(None))
        elif penanggung_jawab_id is not None:
            conditions.append(Aspirasi.penanggung_jawab_id == penanggung_jawab_id)

        if search and search.strip():
            conditions.append(cls._privacy_safe_search_condition(search))

        count_stmt = select(func.count(Aspirasi.id)).where(*conditions)
        total_items = int((await session.execute(count_stmt)).scalar_one() or 0)

        items_stmt = (
            select(Aspirasi)
            .options(
                load_only(
                    Aspirasi.id,
                    Aspirasi.kode_pelacakan,
                    Aspirasi.nomor_kasus,
                    Aspirasi.judul,
                    Aspirasi.kategori_id,
                    Aspirasi.unit_tujuan_id,
                    Aspirasi.unit_tujuan,
                    Aspirasi.status_verifikasi,
                    Aspirasi.status,
                    Aspirasi.urgensi,
                    Aspirasi.is_publik,
                    Aspirasi.dieskalasi,
                    Aspirasi.mode_identitas,
                    Aspirasi.nama_pelapor,
                    Aspirasi.nim_pelapor,
                    Aspirasi.penanggung_jawab_id,
                    Aspirasi.tenggat_sla,
                    Aspirasi.selesai_pada,
                    Aspirasi.created_at,
                    Aspirasi.updated_at,
                ),
                joinedload(Aspirasi.kategori).load_only(Kategori.id, Kategori.nama),
                joinedload(Aspirasi.penanggung_jawab).load_only(
                    Pengguna.id,
                    Pengguna.nama,
                    Pengguna.peran,
                ),
            )
            .where(*conditions)
            .order_by(*cls._build_order_clauses(sort_by, sort_order))
            .offset((page - 1) * limit)
            .limit(limit)
        )
        items = list((await session.execute(items_stmt)).unique().scalars().all())
        return items, total_items

    @staticmethod
    async def lock_aspiration_for_update(
        session: AsyncSession,
        aspiration_id: int,
    ) -> Optional[int]:
        """Acquire a row-level InnoDB FOR UPDATE lock on an active aspiration before workflow mutation."""
        stmt = (
            select(Aspirasi.id)
            .where(
                Aspirasi.id == aspiration_id,
                Aspirasi.deleted_at.is_(None),
            )
            .with_for_update()
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    @classmethod
    async def get_aspiration_detail_by_id(
        cls,
        session: AsyncSession,
        aspiration_id: int,
        *,
        for_update: bool = False,
    ) -> Optional[Aspirasi]:
        stmt = (
            select(Aspirasi)
            .options(*cls._detail_load_options())
            .execution_options(populate_existing=True)
            .where(
                Aspirasi.id == aspiration_id,
                Aspirasi.deleted_at.is_(None),
            )
        )
        if for_update:
            stmt = stmt.with_for_update()
        return (await session.execute(stmt)).scalar_one_or_none()

    @classmethod
    async def get_case_detail_by_id(
        cls,
        session: AsyncSession,
        case_id: int,
    ) -> Optional[Aspirasi]:
        stmt = (
            select(Aspirasi)
            .options(*cls._detail_load_options())
            .execution_options(populate_existing=True)
            .where(
                Aspirasi.id == case_id,
                Aspirasi.deleted_at.is_(None),
                Aspirasi.status_verifikasi == StatusVerifikasi.DITERUSKAN_KASUS,
                Aspirasi.nomor_kasus.is_not(None),
            )
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    @staticmethod
    async def get_active_category_by_id(
        session: AsyncSession,
        category_id: int,
    ) -> Optional[Kategori]:
        stmt = select(Kategori).where(
            Kategori.id == category_id,
            Kategori.is_active.is_(True),
            Kategori.deleted_at.is_(None),
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    @staticmethod
    async def get_pic_candidate_by_id(
        session: AsyncSession,
        user_id: int,
    ) -> Optional[Pengguna]:
        stmt = (
            select(Pengguna)
            .options(selectinload(Pengguna.profil_pengurus))
            .where(
                Pengguna.id == user_id,
                Pengguna.deleted_at.is_(None),
            )
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    @staticmethod
    async def count_active_cases_for_pic(
        session: AsyncSession,
        pic_user_id: int,
    ) -> int:
        stmt = select(func.count(Aspirasi.id)).where(
            Aspirasi.deleted_at.is_(None),
            Aspirasi.status_verifikasi == StatusVerifikasi.DITERUSKAN_KASUS,
            Aspirasi.nomor_kasus.is_not(None),
            Aspirasi.penanggung_jawab_id == pic_user_id,
            Aspirasi.status.in_(ACTIVE_CASE_STATUSES),
        )
        return int((await session.execute(stmt)).scalar_one() or 0)

    @staticmethod
    async def get_attachment_with_aspiration_by_id(
        session: AsyncSession,
        attachment_id: int,
    ) -> Optional[Lampiran]:
        stmt = (
            select(Lampiran)
            .join(Lampiran.aspirasi)
            .options(selectinload(Lampiran.aspirasi))
            .where(
                Lampiran.id == attachment_id,
                Lampiran.deleted_at.is_(None),
                Aspirasi.deleted_at.is_(None),
            )
        )
        return (await session.execute(stmt)).scalar_one_or_none()
