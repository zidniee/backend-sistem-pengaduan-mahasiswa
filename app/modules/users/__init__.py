from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from app.modules.users.models import (
        ROLE_LABELS,
        KetersediaanPengurus,
        Pengguna,
        PeranPengguna,
        ProfilMahasiswa,
        ProfilPengurus,
    )
    from app.modules.users.repository import UserRepository
    from app.modules.users.router import router as users_router
    from app.modules.users.schemas import (
        CreateUserRequest,
        ManagedUserResponse,
        StaffProfileInput,
        StaffProfileResponse,
        UpdateUserProfileRequest,
        UpdateUserRoleRequest,
        UpdateUserStatusRequest,
        UserDetailResponse,
        UserListResponse,
        UserMutationResponse,
    )
    from app.modules.users.service import UserManagementService

_EXPORTS: dict[str, tuple[str, str]] = {
    "ROLE_LABELS": ("app.modules.users.models", "ROLE_LABELS"),
    "KetersediaanPengurus": ("app.modules.users.models", "KetersediaanPengurus"),
    "Pengguna": ("app.modules.users.models", "Pengguna"),
    "PeranPengguna": ("app.modules.users.models", "PeranPengguna"),
    "ProfilPengurus": ("app.modules.users.models", "ProfilPengurus"),
    "ProfilMahasiswa": ("app.modules.users.models", "ProfilMahasiswa"),
    "UserRepository": ("app.modules.users.repository", "UserRepository"),
    "users_router": ("app.modules.users.router", "router"),
    "UserManagementService": ("app.modules.users.service", "UserManagementService"),
    "StaffProfileInput": ("app.modules.users.schemas", "StaffProfileInput"),
    "StaffProfileResponse": ("app.modules.users.schemas", "StaffProfileResponse"),
    "ManagedUserResponse": ("app.modules.users.schemas", "ManagedUserResponse"),
    "UserListResponse": ("app.modules.users.schemas", "UserListResponse"),
    "UserDetailResponse": ("app.modules.users.schemas", "UserDetailResponse"),
    "UserMutationResponse": ("app.modules.users.schemas", "UserMutationResponse"),
    "CreateUserRequest": ("app.modules.users.schemas", "CreateUserRequest"),
    "UpdateUserProfileRequest": ("app.modules.users.schemas", "UpdateUserProfileRequest"),
    "UpdateUserRoleRequest": ("app.modules.users.schemas", "UpdateUserRoleRequest"),
    "UpdateUserStatusRequest": ("app.modules.users.schemas", "UpdateUserStatusRequest"),
}

__all__ = list(_EXPORTS.keys())


def __getattr__(name: str) -> Any:
    target = _EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_path, attr_name = target
    value = getattr(import_module(module_path), attr_name)
    globals()[name] = value
    return value
