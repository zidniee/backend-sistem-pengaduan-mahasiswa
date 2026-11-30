import enum
from typing import Union


class PermissionCode(str, enum.Enum):
    """Canonical RBAC permission codes grounded in requirement_api.md."""

    ASPIRATION_CREATE = "aspiration.create"
    ASPIRATION_VIEW = "aspiration.view"
    ASPIRATION_VERIFY = "aspiration.verify"
    ASPIRATION_ASSIGN = "aspiration.assign"
    ASPIRATION_UPDATE = "aspiration.update"
    ASPIRATION_RESOLVE = "aspiration.resolve"
    CASE_VIEW_OWN = "case.view_own"
    CLASSIFICATION_VALIDATE = "classification.validate"
    DASHBOARD_VIEW = "dashboard.view"
    ADVOCACY_MANAGE = "advocacy.manage"
    REPORT_EXPORT = "report.export"
    # Defined in permission catalog without default grants until planned & approved
    USER_MANAGE = "user.manage"


def normalize_permission_code(permission: Union[PermissionCode, str]) -> str:
    """Normalize a PermissionCode enum or string into its canonical lowercase key."""
    raw = permission.value if isinstance(permission, PermissionCode) else str(permission)
    cleaned = raw.strip().lower()
    if not cleaned:
        raise ValueError("Kode permission tidak boleh kosong.")
    return cleaned
