from datetime import timedelta
from typing import Dict

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import ForbiddenException, UnauthorizedException
from app.core.logging import get_logger
from app.core.security import create_access_token, hash_password, verify_password
from app.modules.auth.schemas import AuthUserResponse, LoginRequest, LoginResponse
from app.modules.users.models import Pengguna, PeranPengguna
from app.modules.users.repository import UserRepository

logger = get_logger(__name__)

# Precomputed once at import to normalize verification timing for unknown identifiers
_DUMMY_ARGON2_HASH: str = hash_password("dpm-ums-anti-enumeration-timing-guard")

_ROLE_LABELS: Dict[PeranPengguna, str] = {
    PeranPengguna.KOORDINATOR: "Ketua Komisi I — Advokasi & Pengawasan",
    PeranPengguna.ANGGOTA: "Anggota Komisi I — Advokasi & Pengawasan",
    PeranPengguna.MAHASISWA: "Mahasiswa UMS",
}


class AuthService:
    """Business logic for credential verification and JWT access token issuance."""

    @staticmethod
    def _build_user_summary(user: Pengguna) -> AuthUserResponse:
        profile = user.profil_pengurus
        return AuthUserResponse(
            id=user.id,
            nama=user.nama,
            email=user.email,
            role=user.peran.value,
            role_label=_ROLE_LABELS.get(user.peran, user.peran.value),
            nomor_induk=user.nomor_induk,
            status_aktif=user.status_aktif,
            komisi=profile.komisi if profile else None,
            jabatan=profile.jabatan if profile else None,
            fakultas=profile.fakultas if profile else None,
            prodi=profile.prodi if profile else None,
        )

    @classmethod
    async def authenticate_login(
        cls,
        session: AsyncSession,
        payload: LoginRequest,
    ) -> LoginResponse:
        """Verify user identifier/password against DB and issue a signed JWT."""
        user = await UserRepository.get_by_login_identifier(session, payload.identifier)

        if user is None:
            verify_password(payload.password, _DUMMY_ARGON2_HASH)
            logger.info("Authentication failed: invalid credentials")
            raise UnauthorizedException(
                message="NIM/Email atau kata sandi tidak valid.",
                code="INVALID_CREDENTIALS",
            )

        # Always verify password before checking status_aktif to avoid enumerating inactive accounts
        if not verify_password(payload.password, user.kata_sandi):
            logger.info("Authentication failed: invalid credentials")
            raise UnauthorizedException(
                message="NIM/Email atau kata sandi tidak valid.",
                code="INVALID_CREDENTIALS",
            )

        if not user.status_aktif:
            logger.warning("Authentication blocked for inactive user_id=%d", user.id)
            raise ForbiddenException(
                message="Akun Anda berstatus non-aktif. Hubungi Sekretariat DPM UMS.",
                code="ACCOUNT_INACTIVE",
            )

        expires_delta = timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
        access_token = create_access_token(
            subject=str(user.id),
            claims={"role": user.peran.value},
            expires_delta=expires_delta,
        )

        logger.info("Authentication succeeded for user_id=%d role=%s", user.id, user.peran.value)
        return LoginResponse(
            access_token=access_token,
            token_type="bearer",
            expires_in=int(expires_delta.total_seconds()),
            user=cls._build_user_summary(user),
            message="Login berhasil.",
        )
