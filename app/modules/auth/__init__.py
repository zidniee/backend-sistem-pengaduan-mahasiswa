from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from app.modules.auth.cookies import require_csrf
    from app.modules.auth.dependencies import CurrentUser, get_current_user
    from app.modules.auth.models import RiwayatRefreshToken, SesiPengguna
    from app.modules.auth.repository import SessionRepository
    from app.modules.auth.router import router as auth_router
    from app.modules.auth.schemas import (
        AuthUserResponse,
        CurrentUserResponse,
        LoginRequest,
        LoginResponse,
        LogoutResponse,
        RefreshResponse,
    )
    from app.modules.auth.service import AuthService

_EXPORTS: dict[str, tuple[str, str]] = {
    "require_csrf": ("app.modules.auth.cookies", "require_csrf"),
    "CurrentUser": ("app.modules.auth.dependencies", "CurrentUser"),
    "get_current_user": ("app.modules.auth.dependencies", "get_current_user"),
    "SesiPengguna": ("app.modules.auth.models", "SesiPengguna"),
    "RiwayatRefreshToken": ("app.modules.auth.models", "RiwayatRefreshToken"),
    "SessionRepository": ("app.modules.auth.repository", "SessionRepository"),
    "auth_router": ("app.modules.auth.router", "router"),
    "AuthUserResponse": ("app.modules.auth.schemas", "AuthUserResponse"),
    "CurrentUserResponse": ("app.modules.auth.schemas", "CurrentUserResponse"),
    "LoginRequest": ("app.modules.auth.schemas", "LoginRequest"),
    "LoginResponse": ("app.modules.auth.schemas", "LoginResponse"),
    "LogoutResponse": ("app.modules.auth.schemas", "LogoutResponse"),
    "RefreshResponse": ("app.modules.auth.schemas", "RefreshResponse"),
    "AuthService": ("app.modules.auth.service", "AuthService"),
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
