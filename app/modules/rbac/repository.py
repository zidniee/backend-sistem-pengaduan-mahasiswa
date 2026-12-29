from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.rbac.models import Permission, Role, RolePermission


class RbacRepository:
    """Database access helpers for live RBAC roles and permissions."""

    @staticmethod
    async def get_active_role_permissions(
        session: AsyncSession,
        role_code: str,
    ) -> tuple[bool, frozenset[str]]:
        """Load active permissions assigned to an active role from MySQL in a single JOIN query.

        Returns `(is_known_active_role, permission_codes)`. Unknown or inactive
        roles fail closed with `(False, frozenset())`.
        """
        normalized = (role_code or "").strip().lower()
        if not normalized:
            return False, frozenset()

        stmt = (
            select(
                Role.is_active.label("role_active"),
                Permission.kode.label("perm_kode"),
                Permission.is_active.label("perm_active"),
            )
            .select_from(Role)
            .outerjoin(RolePermission, Role.id == RolePermission.role_id)
            .outerjoin(Permission, RolePermission.permission_id == Permission.id)
            .where(Role.kode == normalized)
        )
        rows = (await session.execute(stmt)).all()
        if not rows or not bool(rows[0].role_active):
            return False, frozenset()

        active_codes = frozenset(
            row.perm_kode.strip().lower()
            for row in rows
            if row.perm_kode and bool(row.perm_active)
        )
        return True, active_codes
