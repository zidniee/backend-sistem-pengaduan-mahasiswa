"""FastAPI RBAC and CSRF dependency definitions for Commission I workflow routes."""

from typing import Annotated

from fastapi import Depends

from app.modules.auth.cookies import require_csrf
from app.modules.rbac import (
    AuthorizationContext,
    PermissionCode,
    require_any_permission,
    require_permissions,
)

AspirationViewAuth = Annotated[
    AuthorizationContext,
    Depends(require_permissions(PermissionCode.ASPIRATION_VIEW)),
]
AspirationCreateAndVerifyAuth = Annotated[
    AuthorizationContext,
    Depends(
        require_permissions(
            PermissionCode.ASPIRATION_CREATE,
            PermissionCode.ASPIRATION_VERIFY,
        )
    ),
]
AspirationVerifyAuth = Annotated[
    AuthorizationContext,
    Depends(require_permissions(PermissionCode.ASPIRATION_VERIFY)),
]
AspirationAssignAuth = Annotated[
    AuthorizationContext,
    Depends(require_permissions(PermissionCode.ASPIRATION_ASSIGN)),
]
CaseReadAuth = Annotated[
    AuthorizationContext,
    Depends(
        require_any_permission(
            PermissionCode.ASPIRATION_VIEW,
            PermissionCode.CASE_VIEW_OWN,
        )
    ),
]
CaseUpdateAuth = Annotated[
    AuthorizationContext,
    Depends(
        require_any_permission(
            PermissionCode.ASPIRATION_UPDATE,
            PermissionCode.ASPIRATION_RESOLVE,
        )
    ),
]
CsrfProtection = Annotated[None, Depends(require_csrf)]
