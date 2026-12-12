"""Database models package exports without eager cross-module imports.

Core declarative primitives live in `app.models.base`, while explicit metadata
registration lives in `app.models.registry.register_all_models()`. Keeping
top-level imports of `app.modules.*.models` out of this `__init__.py` prevents
circular imports whenever any domain module imports `from app.models.base import Base`.
Accessing `Base` or any domain model/enum export from `app.models` triggers
`register_all_models()` first so `Base.metadata` always includes all 25 tables.
"""

from importlib import import_module
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from app.models.base import (
        MYSQL_TABLE_OPTS,
        Base,
        SoftDeleteMixin,
        TimestampMixin,
        mysql_enum,
        register_mysql_utc_listener,
    )
    from app.models.dependencies import DatabaseSession, get_db
    from app.models.registry import register_all_models
    from app.models.session import AsyncSessionLocal, engine
    from app.modules.advocacy.models import (
        AgendaParlemen,
        Audiensi,
        AudiensiAspirasi,
        FormatEkspor,
        ModePrivasiEkspor,
        RekomendasiIsu,
        RiwayatEkspor,
        StatusAgendaParlemen,
        StatusAudiensi,
        StatusEkspor,
        StatusRekomendasiIsu,
    )
    from app.modules.aspirations.models import (
        Aspirasi,
        Kategori,
        Lampiran,
        ModeIdentitas,
        StatusAspirasi,
        StatusVerifikasi,
        SurveiKepuasan,
        TipeLampiran,
        UrgensiAspirasi,
    )
    from app.modules.auth.models import RiwayatRefreshToken, SesiPengguna
    from app.modules.classification.models import (
        KeputusanValidasiML,
        PrediksiML,
        RiwayatValidasiKlasifikasi,
        StatusInferensiML,
        StatusValidasiML,
        SumberModeML,
    )
    from app.modules.master.models import Fakultas, LokasiKejadian, ProgramStudi, UnitTujuan
    from app.modules.rbac.models import Permission, Role, RolePermission
    from app.modules.users.models import (
        KetersediaanPengurus,
        Pengguna,
        PeranPengguna,
        ProfilMahasiswa,
        ProfilPengurus,
    )
    from app.modules.workflow.models import RiwayatPenugasan, RiwayatStatus

_DIRECT_EXPORTS: dict[str, tuple[str, str]] = {
    "TimestampMixin": ("app.models.base", "TimestampMixin"),
    "SoftDeleteMixin": ("app.models.base", "SoftDeleteMixin"),
    "MYSQL_TABLE_OPTS": ("app.models.base", "MYSQL_TABLE_OPTS"),
    "mysql_enum": ("app.models.base", "mysql_enum"),
    "register_mysql_utc_listener": ("app.models.base", "register_mysql_utc_listener"),
    "register_all_models": ("app.models.registry", "register_all_models"),
    "engine": ("app.models.session", "engine"),
    "AsyncSessionLocal": ("app.models.session", "AsyncSessionLocal"),
    "get_db": ("app.models.dependencies", "get_db"),
    "DatabaseSession": ("app.models.dependencies", "DatabaseSession"),
}

_REGISTERED_MODEL_EXPORTS: dict[str, tuple[str, str]] = {
    "Base": ("app.models.base", "Base"),
    "Fakultas": ("app.modules.master.models", "Fakultas"),
    "ProgramStudi": ("app.modules.master.models", "ProgramStudi"),
    "LokasiKejadian": ("app.modules.master.models", "LokasiKejadian"),
    "UnitTujuan": ("app.modules.master.models", "UnitTujuan"),
    "PeranPengguna": ("app.modules.users.models", "PeranPengguna"),
    "KetersediaanPengurus": ("app.modules.users.models", "KetersediaanPengurus"),
    "Pengguna": ("app.modules.users.models", "Pengguna"),
    "ProfilPengurus": ("app.modules.users.models", "ProfilPengurus"),
    "ProfilMahasiswa": ("app.modules.users.models", "ProfilMahasiswa"),
    "ModeIdentitas": ("app.modules.aspirations.models", "ModeIdentitas"),
    "StatusVerifikasi": ("app.modules.aspirations.models", "StatusVerifikasi"),
    "StatusAspirasi": ("app.modules.aspirations.models", "StatusAspirasi"),
    "UrgensiAspirasi": ("app.modules.aspirations.models", "UrgensiAspirasi"),
    "TipeLampiran": ("app.modules.aspirations.models", "TipeLampiran"),
    "Kategori": ("app.modules.aspirations.models", "Kategori"),
    "Aspirasi": ("app.modules.aspirations.models", "Aspirasi"),
    "Lampiran": ("app.modules.aspirations.models", "Lampiran"),
    "SurveiKepuasan": ("app.modules.aspirations.models", "SurveiKepuasan"),
    "StatusInferensiML": ("app.modules.classification.models", "StatusInferensiML"),
    "StatusValidasiML": ("app.modules.classification.models", "StatusValidasiML"),
    "KeputusanValidasiML": ("app.modules.classification.models", "KeputusanValidasiML"),
    "SumberModeML": ("app.modules.classification.models", "SumberModeML"),
    "PrediksiML": ("app.modules.classification.models", "PrediksiML"),
    "RiwayatValidasiKlasifikasi": (
        "app.modules.classification.models",
        "RiwayatValidasiKlasifikasi",
    ),
    "RiwayatStatus": ("app.modules.workflow.models", "RiwayatStatus"),
    "RiwayatPenugasan": ("app.modules.workflow.models", "RiwayatPenugasan"),
    "StatusAudiensi": ("app.modules.advocacy.models", "StatusAudiensi"),
    "StatusRekomendasiIsu": ("app.modules.advocacy.models", "StatusRekomendasiIsu"),
    "FormatEkspor": ("app.modules.advocacy.models", "FormatEkspor"),
    "ModePrivasiEkspor": ("app.modules.advocacy.models", "ModePrivasiEkspor"),
    "StatusEkspor": ("app.modules.advocacy.models", "StatusEkspor"),
    "StatusAgendaParlemen": ("app.modules.advocacy.models", "StatusAgendaParlemen"),
    "Audiensi": ("app.modules.advocacy.models", "Audiensi"),
    "AudiensiAspirasi": ("app.modules.advocacy.models", "AudiensiAspirasi"),
    "RekomendasiIsu": ("app.modules.advocacy.models", "RekomendasiIsu"),
    "RiwayatEkspor": ("app.modules.advocacy.models", "RiwayatEkspor"),
    "AgendaParlemen": ("app.modules.advocacy.models", "AgendaParlemen"),
    "SesiPengguna": ("app.modules.auth.models", "SesiPengguna"),
    "RiwayatRefreshToken": ("app.modules.auth.models", "RiwayatRefreshToken"),
    "Role": ("app.modules.rbac.models", "Role"),
    "Permission": ("app.modules.rbac.models", "Permission"),
    "RolePermission": ("app.modules.rbac.models", "RolePermission"),
}

__all__ = [
    "Base",
    "TimestampMixin",
    "SoftDeleteMixin",
    "MYSQL_TABLE_OPTS",
    "mysql_enum",
    "register_mysql_utc_listener",
    "register_all_models",
    "engine",
    "AsyncSessionLocal",
    "get_db",
    "DatabaseSession",
    "Fakultas",
    "ProgramStudi",
    "LokasiKejadian",
    "UnitTujuan",
    "PeranPengguna",
    "KetersediaanPengurus",
    "Pengguna",
    "ProfilPengurus",
    "ProfilMahasiswa",
    "ModeIdentitas",
    "StatusVerifikasi",
    "StatusAspirasi",
    "UrgensiAspirasi",
    "TipeLampiran",
    "Kategori",
    "Aspirasi",
    "Lampiran",
    "SurveiKepuasan",
    "StatusInferensiML",
    "StatusValidasiML",
    "KeputusanValidasiML",
    "SumberModeML",
    "PrediksiML",
    "RiwayatValidasiKlasifikasi",
    "RiwayatStatus",
    "RiwayatPenugasan",
    "StatusAudiensi",
    "StatusRekomendasiIsu",
    "FormatEkspor",
    "ModePrivasiEkspor",
    "StatusEkspor",
    "StatusAgendaParlemen",
    "Audiensi",
    "AudiensiAspirasi",
    "RekomendasiIsu",
    "RiwayatEkspor",
    "AgendaParlemen",
    "SesiPengguna",
    "RiwayatRefreshToken",
    "Role",
    "Permission",
    "RolePermission",
]


def __getattr__(name: str) -> Any:
    direct_target = _DIRECT_EXPORTS.get(name)
    if direct_target is not None:
        module_path, attr_name = direct_target
        value = getattr(import_module(module_path), attr_name)
        globals()[name] = value
        return value

    model_target = _REGISTERED_MODEL_EXPORTS.get(name)
    if model_target is not None:
        from app.models.registry import register_all_models

        register_all_models()
        module_path, attr_name = model_target
        value = getattr(import_module(module_path), attr_name)
        globals()[name] = value
        return value

    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
