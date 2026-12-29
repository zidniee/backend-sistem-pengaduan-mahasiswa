from typing import List, Optional

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload

from app.modules.rbac.models import Permission, Role, RolePermission
from app.modules.users.models import Pengguna, PeranPengguna


def _escape_like_pattern(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class UserRepository:
    """Data access helpers for authentication lookup and user management."""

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
        """Fetch a non-deleted user by primary key with optional staff & student profiles."""
        stmt = (
            select(Pengguna)
            .options(
                joinedload(Pengguna.profil_pengurus),
                joinedload(Pengguna.profil_mahasiswa),
            )
            .where(
                Pengguna.id == user_id,
                Pengguna.deleted_at.is_(None),
            )
        )
        return (await session.execute(stmt)).unique().scalar_one_or_none()

    @staticmethod
    async def list_users(
        session: AsyncSession,
        *,
        page: int,
        limit: int,
        search: Optional[str] = None,
        role: Optional[PeranPengguna] = None,
        status_aktif: Optional[bool] = None,
    ) -> tuple[List[Pengguna], int]:
        """Return deterministically ordered, paginated non-deleted users with filters."""
        conditions = [Pengguna.deleted_at.is_(None)]

        if search and search.strip():
            pattern = f"%{_escape_like_pattern(search.strip().lower())}%"
            conditions.append(
                or_(
                    func.lower(Pengguna.nama).like(pattern, escape="\\"),
                    func.lower(Pengguna.email).like(pattern, escape="\\"),
                    func.lower(Pengguna.nomor_induk).like(pattern, escape="\\"),
                )
            )

        if role is not None:
            conditions.append(Pengguna.peran == role)

        if status_aktif is not None:
            conditions.append(Pengguna.status_aktif.is_(status_aktif))

        count_stmt = select(func.count(Pengguna.id)).where(*conditions)
        total_items = int((await session.execute(count_stmt)).scalar_one() or 0)

        items_stmt = (
            select(Pengguna)
            .options(selectinload(Pengguna.profil_pengurus))
            .where(*conditions)
            .order_by(Pengguna.id.asc())
            .offset((page - 1) * limit)
            .limit(limit)
        )
        items = list((await session.execute(items_stmt)).scalars().all())
        return items, total_items

    @staticmethod
    async def exists_by_email(
        session: AsyncSession,
        email: str,
        *,
        exclude_user_id: Optional[int] = None,
    ) -> bool:
        """Check whether email is already claimed by another user record in DB."""
        conditions = [func.lower(Pengguna.email) == email.strip().lower()]
        if exclude_user_id is not None:
            conditions.append(Pengguna.id != exclude_user_id)
        stmt = select(Pengguna.id).where(*conditions).limit(1)
        return (await session.execute(stmt)).scalar_one_or_none() is not None

    @staticmethod
    async def exists_by_nomor_induk(
        session: AsyncSession,
        nomor_induk: str,
        *,
        exclude_user_id: Optional[int] = None,
    ) -> bool:
        """Check whether NIM/NIK is already claimed by another user record in DB."""
        conditions = [func.lower(Pengguna.nomor_induk) == nomor_induk.strip().lower()]
        if exclude_user_id is not None:
            conditions.append(Pengguna.id != exclude_user_id)
        stmt = select(Pengguna.id).where(*conditions).limit(1)
        return (await session.execute(stmt)).scalar_one_or_none() is not None

    @staticmethod
    async def count_active_users_with_permission(
        session: AsyncSession,
        permission_code: str,
    ) -> int:
        """Count active, non-deleted users whose active RBAC role grants `permission_code`."""
        stmt = (
            select(func.count(func.distinct(Pengguna.id)))
            .select_from(Pengguna)
            .join(Role, Pengguna.peran == Role.kode)
            .join(RolePermission, Role.id == RolePermission.role_id)
            .join(Permission, RolePermission.permission_id == Permission.id)
            .where(
                Pengguna.deleted_at.is_(None),
                Pengguna.status_aktif.is_(True),
                Role.is_active.is_(True),
                Permission.is_active.is_(True),
                Permission.kode == permission_code,
            )
        )
        return int((await session.execute(stmt)).scalar_one() or 0)
