"""RBAC and CSRF dependency guards for Commission I Advocacy Management endpoints."""

from typing import Annotated

from fastapi import Depends

from app.modules.auth.cookies import require_csrf
from app.modules.rbac import AuthorizationContext, PermissionCode, require_permissions

AdvocacyManageAuth = Annotated[
    AuthorizationContext,
    Depends(require_permissions(PermissionCode.ADVOCACY_MANAGE)),
]
CsrfProtection = Annotated[None, Depends(require_csrf)]
