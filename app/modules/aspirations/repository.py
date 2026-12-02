from typing import List, Optional

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.modules.aspirations.models import Aspirasi, Kategori, Lampiran
from app.modules.master.models import Fakultas, LokasiKejadian, ProgramStudi
from app.modules.workflow.models import RiwayatStatus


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
    ) -> tuple[List[Aspirasi], int]:
        """List strictly published (`is_publik=True`), non-deleted aspirations ordered newest first."""
        conditions = [
            Aspirasi.is_publik.is_(True),
            Aspirasi.deleted_at.is_(None),
        ]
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
