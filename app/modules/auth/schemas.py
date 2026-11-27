from typing import Optional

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
        description="Pertahankan sesi cookie di browser sesuai masa berlaku token",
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
    """Sanitized authenticated user profile returned in login responses."""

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


class LoginResponse(BaseModel):
    """Response payload containing issued JWT access token and sanitized user info."""

    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: AuthUserResponse
    message: str = "Login berhasil."
