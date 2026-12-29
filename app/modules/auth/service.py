from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import secrets
from typing import Dict, List, Optional, Sequence
import uuid

import jwt
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import ForbiddenException, UnauthorizedException
from app.core.logging import get_logger
from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from app.modules.auth.models import SesiPengguna
from app.modules.auth.repository import (
    SessionRepository,
    ensure_utc_datetime,
    hash_refresh_token,
)
from app.modules.auth.schemas import (
    AuthUserResponse,
    LoginRequest,
    LoginResponse,
    LogoutResponse,
    RefreshResponse,
)
from app.modules.rbac.repository import RbacRepository
from app.modules.users.models import Pengguna, PeranPengguna, ROLE_LABELS
from app.modules.users.repository import UserRepository

logger = get_logger(__name__)

# Precomputed once at import to normalize verification timing for unknown identifiers
_DUMMY_ARGON2_HASH: str = hash_password("dpm-ums-anti-enumeration-timing-guard")
_DEFAULT_GET_USER_WITH_PROFILE = UserRepository.get_by_id_with_profile


@dataclass(frozen=True)
class _BaseCookieIssueResult:
    """Internal token bundle shared across cookie-issuing auth endpoints."""

    access_token: str
    refresh_token: str
    csrf_token: str
    access_max_age: int
    refresh_max_age: int


@dataclass(frozen=True)
class LoginCookieIssueResult(_BaseCookieIssueResult):
    """Internal result carrying sanitized JSON payload plus cookie tokens for login."""

    response: LoginResponse


@dataclass(frozen=True)
class RefreshCookieIssueResult(_BaseCookieIssueResult):
    """Internal result carrying sanitized JSON payload plus cookie tokens for refresh."""

    response: RefreshResponse


class AuthService:
    """Business logic for credential verification, cookie session validation, and logout."""

    @staticmethod
    def serialize_user(
        user: Pengguna,
        permissions: Optional[Sequence[str]] = None,
    ) -> AuthUserResponse:
        """Convert DB Pengguna entity and optional staff profile to safe response schema."""
        profile = user.profil_pengurus
        normalized_permissions = sorted({perm for perm in (permissions or []) if perm})
        return AuthUserResponse(
            id=user.id,
            nama=user.nama,
            email=user.email,
            role=user.peran.value,
            role_label=ROLE_LABELS.get(user.peran, user.peran.value),
            nomor_induk=user.nomor_induk,
            status_aktif=user.status_aktif,
            komisi=profile.komisi if profile else None,
            jabatan=profile.jabatan if profile else None,
            fakultas=profile.fakultas if profile else None,
            prodi=profile.prodi if profile else None,
            permissions=normalized_permissions,
        )

    @staticmethod
    def _build_user_summary(
        user: Pengguna,
        permissions: Optional[Sequence[str]] = None,
    ) -> AuthUserResponse:
        return AuthService.serialize_user(user, permissions=permissions)

    @staticmethod
    async def resolve_user_permissions(
        session: AsyncSession,
        user: Pengguna,
    ) -> List[str]:
        """Resolve active RBAC permissions for the user's current role from MySQL."""
        is_known_role, role_permissions = await RbacRepository.get_active_role_permissions(
            session,
            user.peran.value,
        )
        if not is_known_role:
            return []
        return sorted(role_permissions)

    @classmethod
    async def authenticate_login(
        cls,
        session: AsyncSession,
        payload: LoginRequest,
        *,
        client_ip: Optional[str] = None,
        user_agent: Optional[str] = None,
    ) -> LoginCookieIssueResult:
        """Verify credentials, create stateful DB session, and return cookie tokens."""
        user = await UserRepository.get_by_login_identifier(session, payload.identifier)

        if user is None:
            verify_password(payload.password, _DUMMY_ARGON2_HASH)
            logger.info("Authentication failed: invalid credentials")
            raise UnauthorizedException(
                message="NIM/Email atau kata sandi tidak valid.",
                code="INVALID_CREDENTIALS",
            )

        # Verify password before checking status_aktif to avoid enumerating inactive accounts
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

        now_utc = datetime.now(timezone.utc)
        access_delta = timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
        refresh_days = (
            settings.REMEMBER_REFRESH_TOKEN_EXPIRE_DAYS
            if payload.remember_me
            else settings.REFRESH_TOKEN_EXPIRE_DAYS
        )
        refresh_delta = timedelta(days=refresh_days)

        session_id = uuid.uuid4().hex
        raw_refresh_token = secrets.token_urlsafe(48)
        csrf_token = secrets.token_urlsafe(32)

        await SessionRepository.create_session(
            session,
            session_id=session_id,
            pengguna_id=user.id,
            refresh_token_hash=hash_refresh_token(raw_refresh_token),
            remember_me=payload.remember_me,
            expires_at=now_utc + refresh_delta,
            ip_address=client_ip,
            user_agent=user_agent,
        )
        permissions = await cls.resolve_user_permissions(session, user)
        await session.commit()

        access_token = create_access_token(
            subject=str(user.id),
            claims={"sid": session_id, "role": user.peran.value},
            expires_delta=access_delta,
        )

        logger.info("Authentication succeeded for user_id=%d role=%s", user.id, user.peran.value)
        return LoginCookieIssueResult(
            response=LoginResponse(
                user=cls._build_user_summary(user, permissions=permissions),
                message="Login berhasil.",
            ),
            access_token=access_token,
            refresh_token=raw_refresh_token,
            csrf_token=csrf_token,
            access_max_age=int(access_delta.total_seconds()),
            refresh_max_age=int(refresh_delta.total_seconds()),
        )

    @classmethod
    async def authenticate_access_session(
        cls,
        session: AsyncSession,
        raw_access_token: Optional[str],
        *,
        with_staff_profile: bool = False,
        with_student_profile: bool = False,
    ) -> Pengguna:
        """Validate cookie JWT, confirm unrevoked DB session, and return active DB Pengguna."""
        if not raw_access_token or not raw_access_token.strip():
            raise UnauthorizedException(
                message="Sesi tidak ditemukan atau telah berakhir. Silakan login kembali.",
                code="UNAUTHENTICATED",
            )

        claims = decode_access_token(raw_access_token)
        raw_sub = claims.get("sub")
        session_id = claims.get("sid")
        if not isinstance(raw_sub, str) or not isinstance(session_id, str) or not session_id.strip():
            raise UnauthorizedException(
                message="Token sesi tidak valid.",
                code="INVALID_TOKEN",
            )

        try:
            user_id = int(raw_sub)
        except ValueError as exc:
            raise UnauthorizedException(
                message="Token sesi tidak valid.",
                code="INVALID_TOKEN",
            ) from exc

        now_utc = datetime.now(timezone.utc)
        use_fast_join = (
            UserRepository.get_by_id_with_profile is _DEFAULT_GET_USER_WITH_PROFILE
        )

        if use_fast_join:
            pair = await SessionRepository.get_session_and_user_by_session_id(
                session,
                session_id,
                with_staff_profile=with_staff_profile,
                with_student_profile=with_student_profile,
            )
            if pair is None:
                raise UnauthorizedException(
                    message="Sesi telah berakhir atau dicabut. Silakan login kembali.",
                    code="SESSION_REVOKED",
                )
            sesi, user = pair
            if (
                sesi.pengguna_id != user_id
                or sesi.revoked_at is not None
                or ensure_utc_datetime(sesi.expires_at) <= now_utc
            ):
                raise UnauthorizedException(
                    message="Sesi telah berakhir atau dicabut. Silakan login kembali.",
                    code="SESSION_REVOKED",
                )
            if user.deleted_at is not None:
                raise UnauthorizedException(
                    message="Pengguna tidak ditemukan atau sesi tidak valid.",
                    code="UNAUTHENTICATED",
                )
        else:
            sesi = await SessionRepository.get_by_session_id(session, session_id)
            if (
                sesi is None
                or sesi.pengguna_id != user_id
                or sesi.revoked_at is not None
                or ensure_utc_datetime(sesi.expires_at) <= now_utc
            ):
                raise UnauthorizedException(
                    message="Sesi telah berakhir atau dicabut. Silakan login kembali.",
                    code="SESSION_REVOKED",
                )
            user = await UserRepository.get_by_id_with_profile(session, user_id)
            if user is None:
                raise UnauthorizedException(
                    message="Pengguna tidak ditemukan atau sesi tidak valid.",
                    code="UNAUTHENTICATED",
                )

        if not user.status_aktif:
            raise ForbiddenException(
                message="Akun Anda berstatus non-aktif. Hubungi Sekretariat DPM UMS.",
                code="ACCOUNT_INACTIVE",
            )

        return user

    @classmethod
    async def get_current_user_from_access_token(
        cls,
        session: AsyncSession,
        raw_access_token: Optional[str],
    ) -> AuthUserResponse:
        """Validate cookie session and return serialized sanitized user summary."""
        user = await cls.authenticate_access_session(
            session,
            raw_access_token,
            with_staff_profile=True,
        )
        permissions = await cls.resolve_user_permissions(session, user)
        return cls.serialize_user(user, permissions=permissions)

    @staticmethod
    def _extract_sid_from_signed_access_token(raw_access_token: Optional[str]) -> Optional[str]:
        if not raw_access_token or not raw_access_token.strip():
            return None
        try:
            claims = jwt.decode(
                raw_access_token,
                settings.SECRET_KEY,
                algorithms=[settings.ALGORITHM],
                options={"verify_exp": False},
            )
            sid = claims.get("sid")
            return sid if isinstance(sid, str) and sid.strip() else None
        except jwt.InvalidTokenError:
            return None

    @classmethod
    async def logout_session(
        cls,
        session: AsyncSession,
        *,
        raw_access_token: Optional[str],
        raw_refresh_token: Optional[str],
    ) -> LogoutResponse:
        """Idempotently revoke active session & refresh token in DB."""
        session_id = cls._extract_sid_from_signed_access_token(raw_access_token)
        refresh_hash = (
            hash_refresh_token(raw_refresh_token)
            if raw_refresh_token and raw_refresh_token.strip()
            else None
        )

        if session_id or refresh_hash:
            revoked_count = await SessionRepository.revoke_session(
                session,
                session_id=session_id,
                refresh_token_hash=refresh_hash,
            )
            if revoked_count > 0:
                await session.commit()
                logger.info("Session revoked on logout (count=%d)", revoked_count)

        return LogoutResponse(ok=True, message="Sesi berhasil diakhiri.")

    @classmethod
    async def refresh_access_session(
        cls,
        session: AsyncSession,
        raw_refresh_token: Optional[str],
    ) -> RefreshCookieIssueResult:
        """Validate stateful refresh token, detect token reuse, and rotate tokens atomically."""
        if not raw_refresh_token or not raw_refresh_token.strip():
            raise UnauthorizedException(
                message="Refresh token tidak ditemukan.",
                code="REFRESH_TOKEN_INVALID",
            )

        token_hash = hash_refresh_token(raw_refresh_token)
        current_history, sesi = (
            await SessionRepository.get_history_and_lock_session_by_token_hash(
                session,
                token_hash,
            )
        )
        now_utc = datetime.now(timezone.utc)

        if sesi is None:
            raise UnauthorizedException(
                message="Refresh token tidak valid.",
                code="REFRESH_TOKEN_INVALID",
            )

        if sesi.revoked_at is not None:
            if current_history is not None and current_history.rotated_at is not None:
                logger.warning(
                    "Security event: REFRESH_TOKEN_REUSE_DETECTED on revoked session_id=%s user_id=%d presented_generation=%d",
                    sesi.session_id,
                    sesi.pengguna_id,
                    current_history.generation,
                )
            raise UnauthorizedException(
                message="Refresh token telah dicabut dan tidak dapat digunakan lagi.",
                code="REFRESH_TOKEN_REVOKED",
            )

        expires_at_utc = ensure_utc_datetime(sesi.expires_at)
        if expires_at_utc <= now_utc:
            raise UnauthorizedException(
                message="Refresh token telah kedaluwarsa.",
                code="REFRESH_TOKEN_EXPIRED",
            )

        is_reused_or_stale = (
            sesi.refresh_token_hash != token_hash
            or (
                current_history is not None
                and (
                    current_history.rotated_at is not None
                    or current_history.revoked_at is not None
                    or current_history.generation != sesi.token_generation
                )
            )
        )
        if is_reused_or_stale:
            await SessionRepository.revoke_session_family(
                session,
                sesi_id=sesi.id,
                reason="REFRESH_TOKEN_REUSE",
                now_utc=now_utc,
            )
            await session.commit()
            logger.warning(
                "Security event: REFRESH_TOKEN_REUSE_DETECTED session_id=%s user_id=%d presented_generation=%s active_generation=%d",
                sesi.session_id,
                sesi.pengguna_id,
                current_history.generation if current_history is not None else "unknown",
                sesi.token_generation,
            )
            raise UnauthorizedException(
                message="Refresh token telah dicabut karena terdeteksi penggunaan ulang.",
                code="REFRESH_TOKEN_REVOKED",
            )

        user = await UserRepository.get_by_id_with_profile(session, sesi.pengguna_id)
        if user is None:
            await SessionRepository.revoke_session_family(
                session,
                sesi_id=sesi.id,
                reason="USER_NOT_FOUND",
                now_utc=now_utc,
            )
            await session.commit()
            raise UnauthorizedException(
                message="Pengguna tidak ditemukan atau sesi tidak valid.",
                code="UNAUTHENTICATED",
            )

        if not user.status_aktif:
            await SessionRepository.revoke_session_family(
                session,
                sesi_id=sesi.id,
                reason="ACCOUNT_INACTIVE",
                now_utc=now_utc,
            )
            await session.commit()
            logger.warning(
                "Refresh blocked and session revoked for inactive user_id=%d session_id=%s",
                user.id,
                sesi.session_id,
            )
            raise ForbiddenException(
                message="Akun Anda berstatus non-aktif. Hubungi Sekretariat DPM UMS.",
                code="ACCOUNT_INACTIVE",
            )

        remaining_seconds = max(1, int((expires_at_utc - now_utc).total_seconds()))
        configured_access_seconds = int(
            timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES).total_seconds()
        )
        access_max_age = min(remaining_seconds, configured_access_seconds)
        refresh_max_age = remaining_seconds

        new_raw_refresh_token = secrets.token_urlsafe(48)
        new_csrf_token = secrets.token_urlsafe(32)
        await SessionRepository.rotate_refresh_token(
            session,
            sesi=sesi,
            current_history=current_history,
            new_token_hash=hash_refresh_token(new_raw_refresh_token),
            now_utc=now_utc,
        )
        permissions = await cls.resolve_user_permissions(session, user)
        await session.commit()

        access_token = create_access_token(
            subject=str(user.id),
            claims={"sid": sesi.session_id, "role": user.peran.value},
            expires_delta=timedelta(seconds=access_max_age),
        )
        logger.info(
            "Refresh token rotated for session_id=%s user_id=%d generation=%d",
            sesi.session_id,
            user.id,
            sesi.token_generation,
        )
        return RefreshCookieIssueResult(
            response=RefreshResponse(
                user=cls._build_user_summary(user, permissions=permissions),
                message="Sesi berhasil diperbarui.",
            ),
            access_token=access_token,
            refresh_token=new_raw_refresh_token,
            csrf_token=new_csrf_token,
            access_max_age=access_max_age,
            refresh_max_age=refresh_max_age,
        )

    @staticmethod
    async def verify_refresh_token(
        session: AsyncSession,
        raw_refresh_token: Optional[str],
    ) -> SesiPengguna:
        """Validate a refresh token against stateful session store (rejects revoked/expired)."""
        if not raw_refresh_token or not raw_refresh_token.strip():
            raise UnauthorizedException(
                message="Refresh token tidak ditemukan.",
                code="REFRESH_TOKEN_INVALID",
            )

        token_hash = hash_refresh_token(raw_refresh_token)
        sesi = await SessionRepository.get_by_refresh_token_hash(session, token_hash)
        now_utc = datetime.now(timezone.utc)

        if sesi is None:
            raise UnauthorizedException(
                message="Refresh token tidak valid.",
                code="REFRESH_TOKEN_INVALID",
            )
        if sesi.revoked_at is not None:
            raise UnauthorizedException(
                message="Refresh token telah dicabut dan tidak dapat digunakan lagi.",
                code="REFRESH_TOKEN_REVOKED",
            )
        if ensure_utc_datetime(sesi.expires_at) <= now_utc:
            raise UnauthorizedException(
                message="Refresh token telah kedaluwarsa.",
                code="REFRESH_TOKEN_EXPIRED",
            )
        return sesi
