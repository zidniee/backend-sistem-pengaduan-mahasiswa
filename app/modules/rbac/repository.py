from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.modules.rbac.models import Role


class RbacRepository:
    """Database access helpers for live RBAC roles and permissions."""

    @staticmethod
    async def get_active_role_permissions(
        session: AsyncSession,
        role_code: str,
    ) -> tuple[bool, frozenset[str]]:
        """Load active permissions assigned to an active role from MySQL.

        Returns `(is_known_active_role, permission_codes)`. Unknown or inactive
        roles fail closed with `(False, frozenset())`.
        """
        normalized = (role_code or "").strip().lower()
        if not normalized:
            return False, frozenset()

        stmt = (
            select(Role)
            .options(selectinload(Role.permissions))
            .where(Role.kode == normalized)
        )
        role = (await session.execute(stmt)).scalar_one_or_none()
        if role is None or not role.is_active:
            return False, frozenset()

        active_codes = frozenset(
            perm.kode.strip().lower()
            for perm in role.permissions
            if perm.is_active and perm.kode
        )
        return True, active_codes
