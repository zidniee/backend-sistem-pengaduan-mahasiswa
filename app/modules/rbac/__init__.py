from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from app.modules.rbac.constants import PermissionCode, normalize_permission_code
    from app.modules.rbac.dependencies import (
        Authorization,
        get_authorization_context,
        require_any_permission,
        require_permissions,
        require_roles,
    )
    from app.modules.rbac.models import Permission, Role, RolePermission
    from app.modules.rbac.policies import (
        DEFAULT_ROLE_PERMISSION_MATRIX,
        PERMISSION_DEFINITIONS,
        ROLE_DEFINITIONS,
        PermissionDefinition,
        RoleDefinition,
    )
    from app.modules.rbac.repository import RbacRepository
    from app.modules.rbac.service import AuthorizationContext, RbacService

_EXPORTS: dict[str, tuple[str, str]] = {
    "PermissionCode": ("app.modules.rbac.constants", "PermissionCode"),
    "normalize_permission_code": ("app.modules.rbac.constants", "normalize_permission_code"),
    "Role": ("app.modules.rbac.models", "Role"),
    "Permission": ("app.modules.rbac.models", "Permission"),
    "RolePermission": ("app.modules.rbac.models", "RolePermission"),
    "RoleDefinition": ("app.modules.rbac.policies", "RoleDefinition"),
    "PermissionDefinition": ("app.modules.rbac.policies", "PermissionDefinition"),
    "ROLE_DEFINITIONS": ("app.modules.rbac.policies", "ROLE_DEFINITIONS"),
    "PERMISSION_DEFINITIONS": ("app.modules.rbac.policies", "PERMISSION_DEFINITIONS"),
    "DEFAULT_ROLE_PERMISSION_MATRIX": (
        "app.modules.rbac.policies",
        "DEFAULT_ROLE_PERMISSION_MATRIX",
    ),
    "RbacRepository": ("app.modules.rbac.repository", "RbacRepository"),
    "AuthorizationContext": ("app.modules.rbac.service", "AuthorizationContext"),
    "RbacService": ("app.modules.rbac.service", "RbacService"),
    "Authorization": ("app.modules.rbac.dependencies", "Authorization"),
    "get_authorization_context": ("app.modules.rbac.dependencies", "get_authorization_context"),
    "require_permissions": ("app.modules.rbac.dependencies", "require_permissions"),
    "require_any_permission": ("app.modules.rbac.dependencies", "require_any_permission"),
    "require_roles": ("app.modules.rbac.dependencies", "require_roles"),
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
