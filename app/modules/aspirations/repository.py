from typing import List

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.aspirations.models import Kategori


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
