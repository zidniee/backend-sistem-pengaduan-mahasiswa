from datetime import datetime, timedelta, timezone
import hmac
import uuid
from typing import Any, Dict, Optional, Tuple

import jwt
from pwdlib import PasswordHash
from pwdlib.hashers.argon2 import Argon2Hasher

from app.core.config import settings
from app.core.exceptions import UnauthorizedException
from app.core.logging import get_logger

logger = get_logger(__name__)

# Argon2id password hasher per requirement_api.md Section 13
_password_hasher = PasswordHash((Argon2Hasher(),))

_MIN_SECRET_KEY_LENGTH = 32
_PLACEHOLDER_SECRETS = {
    "",
    "super-secret-key-change-in-production",
    "your_super_secret_jwt_key_here",
    "dev-secret-key-change-before-production-min-32-chars",
    "changeme",
    "secret",
}


def hash_password(plain_password: str) -> str:
    """Hash a plaintext password using Argon2id with a unique random salt."""
    if not isinstance(plain_password, str) or len(plain_password) == 0:
        raise ValueError("Kata sandi tidak boleh kosong.")
    return _password_hasher.hash(plain_password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a plaintext password against a stored Argon2id hash safely."""
    if (
        not isinstance(plain_password, str)
        or not isinstance(hashed_password, str)
        or not plain_password
        or not hashed_password
    ):
        return False
    try:
        return bool(_password_hasher.verify(plain_password, hashed_password))
    except Exception:
        return False


def verify_and_update_password(
    plain_password: str,
    hashed_password: str,
) -> Tuple[bool, Optional[str]]:
    """Verify password and return a refreshed hash if parameters need upgrading."""
    if (
        not isinstance(plain_password, str)
        or not isinstance(hashed_password, str)
        or not plain_password
        or not hashed_password
    ):
        return False, None
    try:
        return _password_hasher.verify_and_update(plain_password, hashed_password)
    except Exception:
        return False, None


def constant_time_compare(value_a: str, value_b: str) -> bool:
    """Compare two strings in constant time to prevent timing side-channels."""
    return hmac.compare_digest(value_a.encode("utf-8"), value_b.encode("utf-8"))


def validate_security_config() -> None:
    """Validate SECRET_KEY strength; fail fast in production if weak or placeholder."""
    secret = (settings.SECRET_KEY or "").strip()
    is_weak = secret in _PLACEHOLDER_SECRETS or len(secret) < _MIN_SECRET_KEY_LENGTH
    if not is_weak:
        return

    if settings.APP_ENV.strip().lower() == "production":
        raise RuntimeError(
            f"SECRET_KEY wajib dikonfigurasi minimal {_MIN_SECRET_KEY_LENGTH} karakter acak yang aman pada mode production."
        )

    logger.warning(
        "SECRET_KEY menggunakan nilai pengembangan atau panjang kurang dari %d karakter; ganti sebelum production.",
        _MIN_SECRET_KEY_LENGTH,
    )


def create_access_token(
    subject: str,
    claims: Optional[Dict[str, Any]] = None,
    expires_delta: Optional[timedelta] = None,
) -> str:
    """Create a signed UTC JWT token containing standard claims (`sub`, `iat`, `exp`, `jti`)."""
    if not isinstance(subject, str) or not subject.strip():
        raise ValueError("Token subject tidak boleh kosong.")

    now = datetime.now(timezone.utc)
    lifetime = expires_delta or timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    payload: Dict[str, Any] = {}
    if claims:
        payload.update(claims)

    # Reserved claims always take precedence over caller-supplied extras
    payload.update(
        {
            "sub": subject,
            "iat": now,
            "exp": now + lifetime,
            "jti": uuid.uuid4().hex,
        }
    )
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def decode_access_token(token: str) -> Dict[str, Any]:
    """Decode and validate a signed JWT token; raise UnauthorizedException on failure."""
    if not isinstance(token, str) or not token.strip():
        raise UnauthorizedException(
            message="Token akses tidak ditemukan.",
            code="UNAUTHENTICATED",
        )
    try:
        decoded = jwt.decode(
            token,
            settings.SECRET_KEY,
            algorithms=[settings.ALGORITHM],
            options={"require": ["exp", "sub"]},
        )
        return dict(decoded)
    except jwt.ExpiredSignatureError as exc:
        raise UnauthorizedException(
            message="Sesi token telah kedaluwarsa. Silakan login kembali.",
            code="TOKEN_EXPIRED",
        ) from exc
    except jwt.InvalidTokenError as exc:
        raise UnauthorizedException(
            message="Token sesi tidak valid.",
            code="INVALID_TOKEN",
        ) from exc
