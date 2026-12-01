from datetime import datetime
import re
from typing import List, Optional

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from app.core.response import PaginationMeta
from app.modules.users.models import KetersediaanPengurus

_EMAIL_PATTERN = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")
_NIM_PATTERN = re.compile(r"^[A-Za-z0-9._\-]{3,30}$")
_COMMON_WEAK_PASSWORDS = frozenset(
    {
        "password",
        "password123",
        "12345678",
        "123456789",
        "1234567890",
        "qwerty123",
        "admin123",
        "dpmums123",
        "letmein123",
    }
)


def _clean_required_text(value: str, field_label: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_label} tidak boleh kosong.")
    return cleaned


def _validate_and_normalize_email(value: str) -> str:
    cleaned = value.strip().lower()
    if not cleaned or not _EMAIL_PATTERN.match(cleaned):
        raise ValueError("Format email tidak valid.")
    return cleaned


def _validate_optional_nim(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    if not _NIM_PATTERN.match(cleaned):
        raise ValueError(
            "NIM/NIK harus 3-30 karakter dan hanya boleh memuat huruf, angka, titik, garis bawah, atau tanda hubung."
        )
    return cleaned


def _validate_password_strength(value: str) -> str:
    if not value or not value.strip():
        raise ValueError("Kata sandi tidak boleh kosong.")
    if len(value) < 8:
        raise ValueError("Kata sandi minimal 8 karakter.")
    if value.strip().lower() in _COMMON_WEAK_PASSWORDS:
        raise ValueError("Kata sandi terlalu umum. Gunakan kombinasi yang lebih kuat.")
    has_letter = any(ch.isalpha() for ch in value)
    has_digit = any(ch.isdigit() for ch in value)
    if not (has_letter and has_digit):
        raise ValueError("Kata sandi harus mengandung kombinasi minimal huruf dan angka.")
    return value


class StaffProfileInput(BaseModel):
    """Validated operational Commission I profile input for internal staff users."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    komisi: Optional[str] = Field(default=None, min_length=2, max_length=100)
    jabatan: Optional[str] = Field(default=None, min_length=2, max_length=150)
    fakultas: Optional[str] = Field(default=None, max_length=100)
    prodi: Optional[str] = Field(default=None, max_length=100)
    spesialisasi: Optional[List[str]] = Field(
        default=None,
        validation_alias=AliasChoices("spesialisasi", "spesialisasi_json", "spesialisasiJson"),
    )
    ketersediaan: Optional[KetersediaanPengurus] = None
    kapasitas_maksimal: Optional[int] = Field(
        default=None,
        ge=1,
        le=50,
        validation_alias=AliasChoices("kapasitas_maksimal", "kapasitasMaksimal"),
    )

    @field_validator("komisi", "jabatan", "fakultas", "prodi")
    @classmethod
    def clean_optional_strings(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator("spesialisasi")
    @classmethod
    def clean_specializations(cls, value: Optional[List[str]]) -> Optional[List[str]]:
        if value is None:
            return None
        cleaned_items = [item.strip() for item in value if isinstance(item, str) and item.strip()]
        return cleaned_items


class StaffProfileResponse(BaseModel):
    """Sanitized staff profile view embedded inside managed user responses."""

    komisi: str
    jabatan: str
    fakultas: Optional[str] = None
    prodi: Optional[str] = None
    spesialisasi: Optional[List[str]] = None
    ketersediaan: str
    kapasitas_maksimal: int


class ManagedUserResponse(BaseModel):
    """Sanitized user representation safe for administrative API responses."""

    id: int
    nama: str
    email: str
    role: str
    role_label: str
    nomor_induk: Optional[str] = None
    status_aktif: bool
    created_at: datetime
    updated_at: datetime
    profil_pengurus: Optional[StaffProfileResponse] = None


class UserListResponse(BaseModel):
    """Paginated user management listing response."""

    items: List[ManagedUserResponse]
    meta: PaginationMeta


class UserDetailResponse(BaseModel):
    """Single user detail response."""

    user: ManagedUserResponse


class UserMutationResponse(BaseModel):
    """Response payload for user creation and state-changing updates."""

    user: ManagedUserResponse
    message: str


class CreateUserRequest(BaseModel):
    """Strict payload for creating a new managed user account."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    nama: str = Field(..., min_length=2, max_length=150)
    email: str = Field(..., min_length=5, max_length=150)
    password: str = Field(..., min_length=8, max_length=128)
    role: str = Field(..., min_length=1, max_length=50)
    nomor_induk: Optional[str] = Field(
        default=None,
        max_length=30,
        validation_alias=AliasChoices("nomor_induk", "nomorInduk", "nim"),
    )
    status_aktif: bool = Field(
        default=True,
        validation_alias=AliasChoices("status_aktif", "statusAktif"),
    )
    profil_pengurus: Optional[StaffProfileInput] = Field(
        default=None,
        validation_alias=AliasChoices("profil_pengurus", "profilPengurus"),
    )

    @field_validator("nama")
    @classmethod
    def validate_nama(cls, value: str) -> str:
        cleaned = _clean_required_text(value, "Nama")
        if len(cleaned) < 2:
            raise ValueError("Nama minimal 2 karakter.")
        return cleaned

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        return _validate_and_normalize_email(value)

    @field_validator("password")
    @classmethod
    def validate_password(cls, value: str) -> str:
        return _validate_password_strength(value)

    @field_validator("role")
    @classmethod
    def validate_role(cls, value: str) -> str:
        return _clean_required_text(value, "Role").lower()

    @field_validator("nomor_induk")
    @classmethod
    def validate_nomor_induk(cls, value: Optional[str]) -> Optional[str]:
        return _validate_optional_nim(value)

    @model_validator(mode="after")
    def reject_password_matching_identity(self) -> "CreateUserRequest":
        lowered_pw = self.password.strip().lower()
        email_local = self.email.split("@", 1)[0]
        if lowered_pw == self.email or lowered_pw == email_local:
            raise ValueError("Kata sandi tidak boleh sama dengan email pengguna.")
        if self.nomor_induk and lowered_pw == self.nomor_induk.lower():
            raise ValueError("Kata sandi tidak boleh sama dengan NIM/NIK pengguna.")
        return self


class UpdateUserProfileRequest(BaseModel):
    """Profile-only update payload; rejects password, role, status, and permission injection."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    nama: Optional[str] = Field(default=None, min_length=2, max_length=150)
    email: Optional[str] = Field(default=None, min_length=5, max_length=150)
    nomor_induk: Optional[str] = Field(
        default=None,
        max_length=30,
        validation_alias=AliasChoices("nomor_induk", "nomorInduk", "nim"),
    )
    profil_pengurus: Optional[StaffProfileInput] = Field(
        default=None,
        validation_alias=AliasChoices("profil_pengurus", "profilPengurus"),
    )

    @field_validator("nama")
    @classmethod
    def validate_nama(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = _clean_required_text(value, "Nama")
        if len(cleaned) < 2:
            raise ValueError("Nama minimal 2 karakter.")
        return cleaned

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return _validate_and_normalize_email(value)

    @field_validator("nomor_induk")
    @classmethod
    def validate_nomor_induk(cls, value: Optional[str]) -> Optional[str]:
        return _validate_optional_nim(value)

    @model_validator(mode="after")
    def ensure_at_least_one_field(self) -> "UpdateUserProfileRequest":
        if not self.model_fields_set:
            raise ValueError("Minimal satu field profil harus dikirim untuk diperbarui.")
        return self


class UpdateUserRoleRequest(BaseModel):
    """Dedicated payload for controlled role reassignment."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    role: str = Field(..., min_length=1, max_length=50)
    profil_pengurus: Optional[StaffProfileInput] = Field(
        default=None,
        validation_alias=AliasChoices("profil_pengurus", "profilPengurus"),
    )

    @field_validator("role")
    @classmethod
    def validate_role(cls, value: str) -> str:
        return _clean_required_text(value, "Role").lower()


class UpdateUserStatusRequest(BaseModel):
    """Dedicated payload for activating or deactivating a user account."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    status_aktif: bool = Field(
        ...,
        validation_alias=AliasChoices("status_aktif", "statusAktif"),
    )
