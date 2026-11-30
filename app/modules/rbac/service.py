from dataclasses import dataclass
import enum
from typing import Iterable, Optional, Union

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import ForbiddenException, UnauthorizedException
from app.core.logging import get_logger
from app.modules.rbac.constants import PermissionCode, normalize_permission_code
from app.modules.rbac.repository import RbacRepository
from app.modules.users.models import Pengguna, PeranPengguna

logger = get_logger(__name__)


@dataclass(frozen=True)
class AuthorizationContext:
    """Server-side authorization context resolved from live DB user, role, and permissions."""

    user: Pengguna
    role_code: str
    role_known: bool
    permissions: frozenset[str]

    def has_permission(self, permission: Union[PermissionCode, str]) -> bool:
        """Check whether resolved DB role is active and grants `permission`."""
        if not self.role_known:
            return False
        return normalize_permission_code(permission) in self.permissions


class RbacService:
    """Centralized authorization policy evaluation service (fail-closed, least privilege)."""

    @staticmethod
    def _extract_role_code(user: Pengguna) -> str:
        raw_peran = getattr(user, "peran", None)
        if isinstance(raw_peran, enum.Enum):
            return str(raw_peran.value).strip().lower()
        if raw_peran is None:
            return ""
        return str(raw_peran).strip().lower()

    @classmethod
    async def resolve_context(
        cls,
        session: AsyncSession,
        user: Pengguna,
    ) -> AuthorizationContext:
        """Build live AuthorizationContext strictly from DB user state and RBAC tables."""
        if getattr(user, "deleted_at", None) is not None:
            raise UnauthorizedException(
                message="Pengguna tidak ditemukan atau sesi tidak valid.",
                code="UNAUTHENTICATED",
            )
        if not getattr(user, "status_aktif", False):
            raise ForbiddenException(
                message="Akun Anda berstatus non-aktif. Hubungi Sekretariat DPM UMS.",
                code="ACCOUNT_INACTIVE",
            )

        role_code = cls._extract_role_code(user)
        role_known, permissions = await RbacRepository.get_active_role_permissions(
            session,
            role_code,
        )
        if not role_known:
            logger.warning(
                "Unknown or inactive RBAC role encountered (user_id=%s, role=%s)",
                getattr(user, "id", "unknown"),
                role_code or "<empty>",
            )

        return AuthorizationContext(
            user=user,
            role_code=role_code,
            role_known=role_known,
            permissions=permissions,
        )

    @staticmethod
    def ensure_permissions(
        context: AuthorizationContext,
        required_permissions: Iterable[Union[PermissionCode, str]],
        *,
        require_all: bool = True,
    ) -> None:
        """Enforce required permissions; fail closed with generic 403 error message."""
        required = tuple(normalize_permission_code(perm) for perm in required_permissions)
        if not required or not context.role_known:
            raise ForbiddenException(
                message="Akses ditolak. Anda tidak memiliki hak akses untuk tindakan ini.",
                code="FORBIDDEN_PERMISSION",
            )

        if require_all:
            allowed = all(code in context.permissions for code in required)
        else:
            allowed = any(code in context.permissions for code in required)

        if not allowed:
            logger.warning(
                "Permission denied (user_id=%s, role=%s)",
                getattr(context.user, "id", "unknown"),
                context.role_code or "<empty>",
            )
            raise ForbiddenException(
                message="Akses ditolak. Anda tidak memiliki hak akses untuk tindakan ini.",
                code="FORBIDDEN_PERMISSION",
            )

    @staticmethod
    def ensure_roles(
        context: AuthorizationContext,
        allowed_roles: Iterable[Union[PeranPengguna, str]],
    ) -> None:
        """Enforce explicit role membership against known active DB role."""
        normalized_allowed = {
            (r.value if isinstance(r, PeranPengguna) else str(r)).strip().lower()
            for r in allowed_roles
            if str(r).strip()
        }
        if not normalized_allowed or not context.role_known or context.role_code not in normalized_allowed:
            logger.warning(
                "Role denied (user_id=%s, role=%s)",
                getattr(context.user, "id", "unknown"),
                context.role_code or "<empty>",
            )
            raise ForbiddenException(
                message="Akses ditolak. Peran akun Anda tidak berwenang mengakses layanan ini.",
                code="FORBIDDEN_ROLE",
            )

    @staticmethod
    def ensure_case_access(
        context: AuthorizationContext,
        *,
        assignee_id: Optional[int],
        require_update: bool = False,
    ) -> None:
        """Enforce commission-wide or object-level PIC ownership access for cases."""
        if context.has_permission(PermissionCode.ASPIRATION_VIEW):
            return

        required = [PermissionCode.CASE_VIEW_OWN]
        if require_update:
            required.append(PermissionCode.ASPIRATION_UPDATE)
        RbacService.ensure_permissions(context, required, require_all=True)

        if assignee_id is None or assignee_id != context.user.id:
            raise ForbiddenException(
                message="Akses ditolak. Anda hanya dapat mengakses kasus yang ditugaskan kepada Anda.",
                code="FORBIDDEN_CASE_OWNER",
            )
