from typing import Optional

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.modules.users.models import Pengguna


class UserRepository:
    """Data access helpers for user account lookup."""

    @staticmethod
    async def get_by_login_identifier(
        session: AsyncSession,
        identifier: str,
    ) -> Optional[Pengguna]:
        """Find a non-deleted user by case-insensitive email or NIM/NIK (`nomor_induk`)."""
        normalized = identifier.strip().lower()
        if not normalized:
            return None

        stmt = (
            select(Pengguna)
            .options(selectinload(Pengguna.profil_pengurus))
            .where(
                Pengguna.deleted_at.is_(None),
                or_(
                    func.lower(Pengguna.email) == normalized,
                    func.lower(Pengguna.nomor_induk) == normalized,
                ),
            )
        )
        rows = (await session.execute(stmt)).scalars().all()
        if not rows:
            return None
        if len(rows) == 1:
            return rows[0]

        for row in rows:
            if row.email.lower() == normalized:
                return row
        return None

    @staticmethod
    async def get_by_id_with_profile(
        session: AsyncSession,
        user_id: int,
    ) -> Optional[Pengguna]:
        """Fetch a non-deleted user by primary key with optional staff profile."""
        stmt = (
            select(Pengguna)
            .options(selectinload(Pengguna.profil_pengurus))
            .where(
                Pengguna.id == user_id,
                Pengguna.deleted_at.is_(None),
            )
        )
        return (await session.execute(stmt)).scalar_one_or_none()
