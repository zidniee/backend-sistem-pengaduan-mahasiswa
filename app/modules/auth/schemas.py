from typing import List, Optional

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator


class LoginRequest(BaseModel):
    """Request payload for authenticating with email or NIM/NIK and password."""

    model_config = ConfigDict(populate_by_name=True)

    identifier: str = Field(
        ...,
        min_length=1,
        max_length=150,
        description="Email institusi atau NIM/NIK pengguna",
    )
    password: str = Field(
        ...,
        min_length=6,
        max_length=128,
        description="Kata sandi akun (minimal 6 karakter)",
    )
    remember_me: bool = Field(
        default=False,
        validation_alias=AliasChoices("rememberMe", "remember_me"),
        description="Pertahankan sesi refresh cookie lebih lama di browser",
    )

    @field_validator("identifier")
    @classmethod
    def validate_identifier_not_blank(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("NIM atau email wajib diisi.")
        return cleaned

    @field_validator("password")
    @classmethod
    def validate_password_not_blank(cls, value: str) -> str:
        if not value or not value.strip():
            raise ValueError("Kata sandi tidak boleh kosong.")
        return value


class AuthUserResponse(BaseModel):
    """Sanitized authenticated user profile safe for client consumption."""

    id: int
    nama: str
    email: str
    role: str
    role_label: str
    nomor_induk: Optional[str] = None
    status_aktif: bool
    komisi: Optional[str] = None
    jabatan: Optional[str] = None
    fakultas: Optional[str] = None
    prodi: Optional[str] = None
    permissions: List[str] = Field(default_factory=list)


class LoginResponse(BaseModel):
    """Cookie-based login response without exposing tokens in JSON body."""

    user: AuthUserResponse
    message: str = "Login berhasil."


class CurrentUserResponse(BaseModel):
    """Response schema for GET /api/v1/auth/me."""

    user: AuthUserResponse


class RefreshResponse(BaseModel):
    """Cookie-based refresh response without exposing tokens in JSON body."""

    user: AuthUserResponse
    message: str = "Sesi berhasil diperbarui."


class LogoutResponse(BaseModel):
    """Response schema for POST /api/v1/auth/logout."""

    ok: bool = True
    message: str = "Sesi berhasil diakhiri."
