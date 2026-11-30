from typing import Annotated, Awaitable, Callable, Iterable, Tuple, Union

from fastapi import Depends

from app.models.dependencies import DatabaseSession
from app.modules.auth.dependencies import CurrentUser
from app.modules.rbac.constants import PermissionCode, normalize_permission_code
from app.modules.rbac.service import AuthorizationContext, RbacService
from app.modules.users.models import PeranPengguna


async def get_authorization_context(
    current_user: CurrentUser,
    db: DatabaseSession,
) -> AuthorizationContext:
    """Resolve server-side DB RBAC context for an authenticated active user."""
    return await RbacService.resolve_context(db, current_user)


Authorization = Annotated[AuthorizationContext, Depends(get_authorization_context)]


def _build_permission_dependency(
    permissions: Iterable[Union[PermissionCode, str]],
    *,
    require_all: bool,
) -> Callable[[CurrentUser, DatabaseSession], Awaitable[AuthorizationContext]]:
    required: Tuple[str, ...] = tuple(normalize_permission_code(p) for p in permissions)
    if not required:
        raise ValueError("Minimal satu permission wajib ditentukan.")

    async def _dependency(
        current_user: CurrentUser,
        db: DatabaseSession,
    ) -> AuthorizationContext:
        ctx = await RbacService.resolve_context(db, current_user)
        RbacService.ensure_permissions(ctx, required, require_all=require_all)
        return ctx

    return _dependency


def require_permissions(
    *permissions: Union[PermissionCode, str],
) -> Callable[[CurrentUser, DatabaseSession], Awaitable[AuthorizationContext]]:
    """FastAPI dependency enforcing ALL specified permissions from database."""
    return _build_permission_dependency(permissions, require_all=True)


def require_any_permission(
    *permissions: Union[PermissionCode, str],
) -> Callable[[CurrentUser, DatabaseSession], Awaitable[AuthorizationContext]]:
    """FastAPI dependency enforcing AT LEAST ONE specified permission from database."""
    return _build_permission_dependency(permissions, require_all=False)


def require_roles(
    *roles: Union[PeranPengguna, str],
) -> Callable[[CurrentUser, DatabaseSession], Awaitable[AuthorizationContext]]:
    """FastAPI dependency enforcing explicit active role membership from database."""
    allowed_roles: Tuple[str, ...] = tuple(
        (role.value if isinstance(role, PeranPengguna) else str(role)).strip().lower()
        for role in roles
    )
    if not allowed_roles or any(not code for code in allowed_roles):
        raise ValueError("Minimal satu role valid wajib ditentukan.")

    async def _dependency(
        current_user: CurrentUser,
        db: DatabaseSession,
    ) -> AuthorizationContext:
        ctx = await RbacService.resolve_context(db, current_user)
        RbacService.ensure_roles(ctx, allowed_roles)
        return ctx

    return _dependency
