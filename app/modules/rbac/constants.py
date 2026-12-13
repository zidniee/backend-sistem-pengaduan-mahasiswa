import enum
import re
from typing import Optional, Tuple, Union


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


MVP_OPERATIONAL_COMMISSION_CODE: str = "komisi_1"
MVP_OPERATIONAL_COMMISSION_LABEL: str = "Komisi I (Advokasi & Pengawasan)"

# Roadmap struktur organisasi DPM UMS untuk ekspansi pasca-MVP (belum diaktifkan di runtime MVP)
ORGANIZATIONAL_EXPANSION_ROADMAP: Tuple[Tuple[str, str, str], ...] = (
    ("ketua_dpm", "Ketua DPM UMS", "post_mvp_planned"),
    ("sekjen_dpm", "Sekretaris Jenderal DPM UMS", "post_mvp_planned"),
    ("komisi_1", MVP_OPERATIONAL_COMMISSION_LABEL, "mvp_active"),
    ("komisi_2", "Komisi II (Pendanaan)", "post_mvp_planned"),
    ("komisi_3", "Komisi III (Perundang-undangan)", "post_mvp_planned"),
    ("komisi_4", "Komisi IV (Eksternal)", "post_mvp_planned"),
)

_COMMISSION_1_SCOPE_RE = re.compile(
    r"^(komisi[_\s-]*1|komisi[_\s-]+i(?:\s*[\(\-\u2014].*)?)$",
    re.IGNORECASE,
)


def is_commission_in_mvp_scope(komisi: Optional[str]) -> bool:
    """Return True if profile commission label belongs to MVP Commission I or is unset legacy data.

    Explicitly rejects other organizational units/commissions (e.g., Komisi II–IV, Ketua DPM)
    so operational Commission I workflows never cross boundaries while keeping expansion hooks clean.
    """
    if komisi is None:
        return True
    cleaned = " ".join(str(komisi).strip().split())
    if not cleaned:
        return True
    return bool(_COMMISSION_1_SCOPE_RE.match(cleaned))


def normalize_permission_code(permission: Union[PermissionCode, str]) -> str:
    """Normalize a PermissionCode enum or string into its canonical lowercase key."""
    raw = permission.value if isinstance(permission, PermissionCode) else str(permission)
    cleaned = raw.strip().lower()
    if not cleaned:
        raise ValueError("Kode permission tidak boleh kosong.")
    return cleaned
