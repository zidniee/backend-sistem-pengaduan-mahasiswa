from datetime import datetime
import re
from typing import Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.core.response import PaginationMeta

_CODE_PATTERN = re.compile(r"^[A-Za-z0-9._\-]{1,20}$")
_TARGET_UNIT_CODE_PATTERN = re.compile(r"^[A-Za-z0-9._\-]{2,30}$")


def _clean_required_text(value: str, field_label: str, *, min_len: int = 2) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_label} tidak boleh kosong.")
    if len(cleaned) < min_len:
        raise ValueError(f"{field_label} minimal {min_len} karakter.")
    return cleaned


def _clean_optional_code(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    cleaned = value.strip().upper()
    if not cleaned:
        return None
    if not _CODE_PATTERN.match(cleaned):
        raise ValueError(
            "Kode hanya boleh memuat 1-20 karakter huruf, angka, titik, garis bawah, atau tanda hubung."
        )
    return cleaned


def _clean_required_unit_code(value: str) -> str:
    cleaned = value.strip().upper()
    if not cleaned:
        raise ValueError("Kode unit tujuan tidak boleh kosong.")
    if not _TARGET_UNIT_CODE_PATTERN.match(cleaned):
        raise ValueError(
            "Kode unit tujuan hanya boleh memuat 2-30 karakter huruf, angka, titik, garis bawah, atau tanda hubung."
        )
    return cleaned


def _clean_optional_text(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned or None


def _clean_non_null_short_text(value: Optional[str], field_label: str, *, max_len: int) -> str:
    if value is None:
        return ""
    cleaned = value.strip()
    if len(cleaned) > max_len:
        raise ValueError(f"{field_label} maksimal {max_len} karakter.")
    return cleaned


# ===========================================================================
# 1. Public Read-Only Metadata Schemas (/api/v1/meta/*)
# ===========================================================================


class PublicFacultyResponse(BaseModel):
    """Public metadata view of an active faculty for optional dropdown selection."""

    model_config = ConfigDict(from_attributes=True)

    id: int = Field(..., ge=1)
    kode: Optional[str] = None
    nama: str


class PublicFacultyListResponse(BaseModel):
    """Direct domain payload for GET /api/v1/meta/faculties."""

    faculties: List[PublicFacultyResponse] = Field(default_factory=list)


class PublicStudyProgramResponse(BaseModel):
    """Public metadata view of an active study program linked to an active faculty."""

    model_config = ConfigDict(from_attributes=True)

    id: int = Field(..., ge=1)
    fakultas_id: int = Field(..., ge=1)
    kode: Optional[str] = None
    nama: str
    jenjang: str = ""


class PublicStudyProgramListResponse(BaseModel):
    """Direct domain payload for GET /api/v1/meta/study-programs."""

    study_programs: List[PublicStudyProgramResponse] = Field(default_factory=list)


class PublicLocationResponse(BaseModel):
    """Public metadata view of an active incident location."""

    model_config = ConfigDict(from_attributes=True)

    id: int = Field(..., ge=1)
    nama_gedung: str
    lantai: str = ""
    keterangan: Optional[str] = None


class PublicLocationListResponse(BaseModel):
    """Direct domain payload for GET /api/v1/meta/locations."""

    locations: List[PublicLocationResponse] = Field(default_factory=list)


class InternalTargetUnitResponse(BaseModel):
    """Internal operational dropdown view of an active target unit from DB."""

    model_config = ConfigDict(from_attributes=True)

    id: int = Field(..., ge=1)
    kode: str
    nama: str
    deskripsi: Optional[str] = None


class InternalTargetUnitListResponse(BaseModel):
    """Direct domain payload for authenticated GET /api/v1/dashboard/meta/target-units."""

    target_units: List[InternalTargetUnitResponse] = Field(default_factory=list)


# ===========================================================================
# 2. Admin Master Data — Fakultas (/api/v1/admin/meta/faculties)
# ===========================================================================


class AdminFacultyResponse(BaseModel):
    """Administrative representation of a faculty master record."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    kode: Optional[str] = None
    nama: str
    is_active: bool
    created_at: datetime
    updated_at: datetime
    deleted_at: Optional[datetime] = None


class AdminFacultyListResponse(BaseModel):
    """Paginated listing response for faculties."""

    data: List[AdminFacultyResponse]
    meta: PaginationMeta


class AdminFacultyDetailResponse(BaseModel):
    """Single faculty detail response with relational usage summary."""

    item: AdminFacultyResponse
    references: Dict[str, int]
    is_referenced: bool


class AdminFacultyMutationResponse(BaseModel):
    """Response payload for faculty create, update, and soft-delete operations."""

    item: AdminFacultyResponse
    message: str


class FacultyCreateRequest(BaseModel):
    """Strict creation payload for master faculty."""

    model_config = ConfigDict(extra="forbid")

    nama: str = Field(..., min_length=2, max_length=150)
    kode: Optional[str] = Field(default=None, max_length=20)
    is_active: bool = Field(default=True)

    @field_validator("nama")
    @classmethod
    def validate_nama(cls, value: str) -> str:
        return _clean_required_text(value, "Nama fakultas", min_len=2)

    @field_validator("kode")
    @classmethod
    def validate_kode(cls, value: Optional[str]) -> Optional[str]:
        return _clean_optional_code(value)


class FacultyUpdateRequest(BaseModel):
    """Strict partial update payload for master faculty (including deactivate/reactivate)."""

    model_config = ConfigDict(extra="forbid")

    nama: Optional[str] = Field(default=None, min_length=2, max_length=150)
    kode: Optional[str] = Field(default=None, max_length=20)
    is_active: Optional[bool] = Field(default=None)

    @field_validator("nama")
    @classmethod
    def validate_nama(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return _clean_required_text(value, "Nama fakultas", min_len=2)

    @field_validator("kode")
    @classmethod
    def validate_kode(cls, value: Optional[str]) -> Optional[str]:
        return _clean_optional_code(value)

    @model_validator(mode="after")
    def validate_non_empty_and_non_null_required(self) -> "FacultyUpdateRequest":
        if not self.model_fields_set:
            raise ValueError("Minimal satu field harus dikirim untuk diperbarui.")
        if "nama" in self.model_fields_set and self.nama is None:
            raise ValueError("Nama fakultas tidak boleh bernilai null.")
        if "is_active" in self.model_fields_set and self.is_active is None:
            raise ValueError("Status aktif fakultas tidak boleh bernilai null.")
        return self


# ===========================================================================
# 3. Admin Master Data — Program Studi (/api/v1/admin/meta/study-programs)
# ===========================================================================


class AdminStudyProgramResponse(BaseModel):
    """Administrative representation of a study program master record."""

    id: int
    fakultas_id: int
    fakultas_kode: Optional[str] = None
    fakultas_nama: Optional[str] = None
    kode: Optional[str] = None
    nama: str
    jenjang: str
    is_active: bool
    created_at: datetime
    updated_at: datetime
    deleted_at: Optional[datetime] = None


class AdminStudyProgramListResponse(BaseModel):
    """Paginated listing response for study programs."""

    data: List[AdminStudyProgramResponse]
    meta: PaginationMeta


class AdminStudyProgramDetailResponse(BaseModel):
    """Single study program detail response with relational usage summary."""

    item: AdminStudyProgramResponse
    references: Dict[str, int]
    is_referenced: bool


class AdminStudyProgramMutationResponse(BaseModel):
    """Response payload for study program create, update, and soft-delete operations."""

    item: AdminStudyProgramResponse
    message: str


class StudyProgramCreateRequest(BaseModel):
    """Strict creation payload for master study program."""

    model_config = ConfigDict(extra="forbid")

    fakultas_id: int = Field(..., ge=1)
    nama: str = Field(..., min_length=2, max_length=150)
    kode: Optional[str] = Field(default=None, max_length=20)
    jenjang: str = Field(default="", max_length=20)
    is_active: bool = Field(default=True)

    @field_validator("nama")
    @classmethod
    def validate_nama(cls, value: str) -> str:
        return _clean_required_text(value, "Nama program studi", min_len=2)

    @field_validator("kode")
    @classmethod
    def validate_kode(cls, value: Optional[str]) -> Optional[str]:
        return _clean_optional_code(value)

    @field_validator("jenjang", mode="before")
    @classmethod
    def validate_jenjang(cls, value: Optional[str]) -> str:
        if value is not None and not isinstance(value, str):
            raise ValueError("Jenjang harus berupa teks.")
        return _clean_non_null_short_text(value, "Jenjang", max_len=20)


class StudyProgramUpdateRequest(BaseModel):
    """Strict partial update payload for master study program."""

    model_config = ConfigDict(extra="forbid")

    fakultas_id: Optional[int] = Field(default=None, ge=1)
    nama: Optional[str] = Field(default=None, min_length=2, max_length=150)
    kode: Optional[str] = Field(default=None, max_length=20)
    jenjang: Optional[str] = Field(default=None, max_length=20)
    is_active: Optional[bool] = Field(default=None)

    @field_validator("nama")
    @classmethod
    def validate_nama(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return _clean_required_text(value, "Nama program studi", min_len=2)

    @field_validator("kode")
    @classmethod
    def validate_kode(cls, value: Optional[str]) -> Optional[str]:
        return _clean_optional_code(value)

    @field_validator("jenjang", mode="before")
    @classmethod
    def validate_jenjang(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return ""
        if not isinstance(value, str):
            raise ValueError("Jenjang harus berupa teks.")
        return _clean_non_null_short_text(value, "Jenjang", max_len=20)

    @model_validator(mode="after")
    def validate_non_empty_and_non_null_required(self) -> "StudyProgramUpdateRequest":
        if not self.model_fields_set:
            raise ValueError("Minimal satu field harus dikirim untuk diperbarui.")
        if "fakultas_id" in self.model_fields_set and self.fakultas_id is None:
            raise ValueError("fakultas_id tidak boleh bernilai null.")
        if "nama" in self.model_fields_set and self.nama is None:
            raise ValueError("Nama program studi tidak boleh bernilai null.")
        if "is_active" in self.model_fields_set and self.is_active is None:
            raise ValueError("Status aktif program studi tidak boleh bernilai null.")
        return self


# ===========================================================================
# 4. Admin Master Data — Lokasi Kejadian (/api/v1/admin/meta/locations)
# ===========================================================================


class AdminLocationResponse(BaseModel):
    """Administrative representation of an incident location master record."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    nama_gedung: str
    lantai: str
    keterangan: Optional[str] = None
    is_active: bool
    created_at: datetime
    updated_at: datetime
    deleted_at: Optional[datetime] = None


class AdminLocationListResponse(BaseModel):
    """Paginated listing response for incident locations."""

    data: List[AdminLocationResponse]
    meta: PaginationMeta


class AdminLocationDetailResponse(BaseModel):
    """Single location detail response with relational usage summary."""

    item: AdminLocationResponse
    references: Dict[str, int]
    is_referenced: bool


class AdminLocationMutationResponse(BaseModel):
    """Response payload for location create, update, and soft-delete operations."""

    item: AdminLocationResponse
    message: str


class LocationCreateRequest(BaseModel):
    """Strict creation payload for master incident location."""

    model_config = ConfigDict(extra="forbid")

    nama_gedung: str = Field(..., min_length=2, max_length=120)
    lantai: str = Field(default="", max_length=50)
    keterangan: Optional[str] = Field(default=None, max_length=255)
    is_active: bool = Field(default=True)

    @field_validator("nama_gedung")
    @classmethod
    def validate_nama_gedung(cls, value: str) -> str:
        return _clean_required_text(value, "Nama gedung", min_len=2)

    @field_validator("lantai", mode="before")
    @classmethod
    def validate_lantai(cls, value: Optional[str]) -> str:
        if value is not None and not isinstance(value, str):
            raise ValueError("Lantai harus berupa teks.")
        return _clean_non_null_short_text(value, "Lantai", max_len=50)

    @field_validator("keterangan")
    @classmethod
    def validate_keterangan(cls, value: Optional[str]) -> Optional[str]:
        return _clean_optional_text(value)


class LocationUpdateRequest(BaseModel):
    """Strict partial update payload for master incident location."""

    model_config = ConfigDict(extra="forbid")

    nama_gedung: Optional[str] = Field(default=None, min_length=2, max_length=120)
    lantai: Optional[str] = Field(default=None, max_length=50)
    keterangan: Optional[str] = Field(default=None, max_length=255)
    is_active: Optional[bool] = Field(default=None)

    @field_validator("nama_gedung")
    @classmethod
    def validate_nama_gedung(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return _clean_required_text(value, "Nama gedung", min_len=2)

    @field_validator("lantai", mode="before")
    @classmethod
    def validate_lantai(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return ""
        if not isinstance(value, str):
            raise ValueError("Lantai harus berupa teks.")
        return _clean_non_null_short_text(value, "Lantai", max_len=50)

    @field_validator("keterangan")
    @classmethod
    def validate_keterangan(cls, value: Optional[str]) -> Optional[str]:
        return _clean_optional_text(value)

    @model_validator(mode="after")
    def validate_non_empty_and_non_null_required(self) -> "LocationUpdateRequest":
        if not self.model_fields_set:
            raise ValueError("Minimal satu field harus dikirim untuk diperbarui.")
        if "nama_gedung" in self.model_fields_set and self.nama_gedung is None:
            raise ValueError("Nama gedung tidak boleh bernilai null.")
        if "is_active" in self.model_fields_set and self.is_active is None:
            raise ValueError("Status aktif lokasi tidak boleh bernilai null.")
        return self


# ===========================================================================
# 5. Admin Master Data — Kategori Aspirasi (/api/v1/admin/meta/categories)
# ===========================================================================


class AdminCategoryResponse(BaseModel):
    """Administrative representation of an aspiration category master record."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    nama: str
    deskripsi: Optional[str] = None
    target_sla_hari: int
    is_active: bool
    created_at: datetime
    updated_at: datetime
    deleted_at: Optional[datetime] = None


class AdminCategoryListResponse(BaseModel):
    """Paginated listing response for aspiration categories."""

    data: List[AdminCategoryResponse]
    meta: PaginationMeta


class AdminCategoryDetailResponse(BaseModel):
    """Single category detail response with relational usage summary."""

    item: AdminCategoryResponse
    references: Dict[str, int]
    is_referenced: bool


class AdminCategoryMutationResponse(BaseModel):
    """Response payload for category create, update, and soft-delete operations."""

    item: AdminCategoryResponse
    message: str


class CategoryCreateRequest(BaseModel):
    """Strict creation payload for master aspiration category (not tied to final ML labels)."""

    model_config = ConfigDict(extra="forbid")

    nama: str = Field(..., min_length=2, max_length=100)
    deskripsi: Optional[str] = Field(default=None, max_length=1000)
    target_sla_hari: int = Field(default=7, ge=1, le=255)
    is_active: bool = Field(default=True)

    @field_validator("nama")
    @classmethod
    def validate_nama(cls, value: str) -> str:
        return _clean_required_text(value, "Nama kategori", min_len=2)

    @field_validator("deskripsi")
    @classmethod
    def validate_deskripsi(cls, value: Optional[str]) -> Optional[str]:
        return _clean_optional_text(value)


class CategoryUpdateRequest(BaseModel):
    """Strict partial update payload for master aspiration category."""

    model_config = ConfigDict(extra="forbid")

    nama: Optional[str] = Field(default=None, min_length=2, max_length=100)
    deskripsi: Optional[str] = Field(default=None, max_length=1000)
    target_sla_hari: Optional[int] = Field(default=None, ge=1, le=255)
    is_active: Optional[bool] = Field(default=None)

    @field_validator("nama")
    @classmethod
    def validate_nama(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return _clean_required_text(value, "Nama kategori", min_len=2)

    @field_validator("deskripsi")
    @classmethod
    def validate_deskripsi(cls, value: Optional[str]) -> Optional[str]:
        return _clean_optional_text(value)

    @model_validator(mode="after")
    def validate_non_empty_and_non_null_required(self) -> "CategoryUpdateRequest":
        if not self.model_fields_set:
            raise ValueError("Minimal satu field harus dikirim untuk diperbarui.")
        if "nama" in self.model_fields_set and self.nama is None:
            raise ValueError("Nama kategori tidak boleh bernilai null.")
        if "target_sla_hari" in self.model_fields_set and self.target_sla_hari is None:
            raise ValueError("target_sla_hari tidak boleh bernilai null.")
        if "is_active" in self.model_fields_set and self.is_active is None:
            raise ValueError("Status aktif kategori tidak boleh bernilai null.")
        return self


# ===========================================================================
# 6. Admin Master Data — Unit Tujuan (/api/v1/admin/meta/target-units)
# ===========================================================================


class AdminTargetUnitResponse(BaseModel):
    """Administrative representation of an operational target unit master record."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    kode: str
    nama: str
    deskripsi: Optional[str] = None
    ml_class_label: Optional[str] = None
    is_ml_canonical: bool
    is_active: bool
    created_at: datetime
    updated_at: datetime
    deleted_at: Optional[datetime] = None


class AdminTargetUnitListResponse(BaseModel):
    """Paginated listing response for target units."""

    data: List[AdminTargetUnitResponse]
    meta: PaginationMeta


class AdminTargetUnitDetailResponse(BaseModel):
    """Single target unit detail response with relational usage summary."""

    item: AdminTargetUnitResponse
    references: Dict[str, int]
    is_referenced: bool


class AdminTargetUnitMutationResponse(BaseModel):
    """Response payload for target unit create, update, and soft-delete operations."""

    item: AdminTargetUnitResponse
    message: str


class TargetUnitCreateRequest(BaseModel):
    """Strict creation payload for master target unit (`ml_class_label` stays NULL)."""

    model_config = ConfigDict(extra="forbid")

    kode: str = Field(..., min_length=2, max_length=30)
    nama: str = Field(..., min_length=2, max_length=150)
    deskripsi: Optional[str] = Field(default=None, max_length=255)
    is_active: bool = Field(default=True)

    @field_validator("kode")
    @classmethod
    def validate_kode(cls, value: str) -> str:
        return _clean_required_unit_code(value)

    @field_validator("nama")
    @classmethod
    def validate_nama(cls, value: str) -> str:
        return _clean_required_text(value, "Nama unit tujuan", min_len=2)

    @field_validator("deskripsi")
    @classmethod
    def validate_deskripsi(cls, value: Optional[str]) -> Optional[str]:
        return _clean_optional_text(value)


class TargetUnitUpdateRequest(BaseModel):
    """Strict partial update payload for master target unit."""

    model_config = ConfigDict(extra="forbid")

    kode: Optional[str] = Field(default=None, min_length=2, max_length=30)
    nama: Optional[str] = Field(default=None, min_length=2, max_length=150)
    deskripsi: Optional[str] = Field(default=None, max_length=255)
    is_active: Optional[bool] = Field(default=None)

    @field_validator("kode")
    @classmethod
    def validate_kode(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return _clean_required_unit_code(value)

    @field_validator("nama")
    @classmethod
    def validate_nama(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return _clean_required_text(value, "Nama unit tujuan", min_len=2)

    @field_validator("deskripsi")
    @classmethod
    def validate_deskripsi(cls, value: Optional[str]) -> Optional[str]:
        return _clean_optional_text(value)

    @model_validator(mode="after")
    def validate_non_empty_and_non_null_required(self) -> "TargetUnitUpdateRequest":
        if not self.model_fields_set:
            raise ValueError("Minimal satu field harus dikirim untuk diperbarui.")
        if "kode" in self.model_fields_set and self.kode is None:
            raise ValueError("Kode unit tujuan tidak boleh bernilai null.")
        if "nama" in self.model_fields_set and self.nama is None:
            raise ValueError("Nama unit tujuan tidak boleh bernilai null.")
        if "is_active" in self.model_fields_set and self.is_active is None:
            raise ValueError("Status aktif unit tujuan tidak boleh bernilai null.")
        return self
