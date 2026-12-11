"""RBAC and CSRF dependency guards for Reporting & Analytics endpoints."""

from typing import Annotated

from fastapi import Depends

from app.modules.auth.cookies import require_csrf
from app.modules.rbac import AuthorizationContext, PermissionCode, require_permissions

ReportExportAuth = Annotated[
    AuthorizationContext,
    Depends(require_permissions(PermissionCode.REPORT_EXPORT)),
]
CsrfProtection = Annotated[None, Depends(require_csrf)]
