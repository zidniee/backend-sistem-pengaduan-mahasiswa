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
    USER_MANAGE = "user.manage"
    # Master data management permissions (Phase 2.2.0 — form master data managed by Ketua Komisi I)
    MASTER_FAKULTAS_MANAGE = "master.fakultas.manage"
    MASTER_PRODI_MANAGE = "master.prodi.manage"
    MASTER_LOKASI_MANAGE = "master.lokasi.manage"
    MASTER_KATEGORI_MANAGE = "master.kategori.manage"
    MASTER_UNIT_TUJUAN_MANAGE = "master.unit_tujuan.manage"


def normalize_permission_code(permission: Union[PermissionCode, str]) -> str:
    """Normalize a PermissionCode enum or string into its canonical lowercase key."""
    raw = permission.value if isinstance(permission, PermissionCode) else str(permission)
    cleaned = raw.strip().lower()
    if not cleaned:
        raise ValueError("Kode permission tidak boleh kosong.")
    return cleaned
