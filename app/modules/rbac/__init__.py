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

__all__ = [
    "PermissionCode",
    "normalize_permission_code",
    "Role",
    "Permission",
    "RolePermission",
    "RoleDefinition",
    "PermissionDefinition",
    "ROLE_DEFINITIONS",
    "PERMISSION_DEFINITIONS",
    "DEFAULT_ROLE_PERMISSION_MATRIX",
    "RbacRepository",
    "AuthorizationContext",
    "RbacService",
    "Authorization",
    "get_authorization_context",
    "require_permissions",
    "require_any_permission",
    "require_roles",
]
