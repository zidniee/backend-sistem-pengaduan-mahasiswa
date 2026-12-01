from datetime import datetime, timedelta, timezone
import hmac
import ipaddress
from urllib.parse import urlparse
import uuid
from typing import Any, Dict, List, Optional, Tuple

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


_LOCAL_INSECURE_HOSTS = {"localhost", "127.0.0.1", "::1", "0.0.0.0"}


def _is_ip_literal(host: str) -> bool:
    try:
        ipaddress.ip_address(host.strip("[]"))
        return True
    except ValueError:
        return False


def _validate_production_cookie_domain(domain: str) -> Optional[str]:
    cleaned = domain.strip()
    if any(ch.isspace() for ch in cleaned):
        return "COOKIE_DOMAIN tidak boleh mengandung spasi."
    if "://" in cleaned or "/" in cleaned or ":" in cleaned or "*" in cleaned:
        return "COOKIE_DOMAIN tidak boleh mengandung skema, path, port, atau wildcard '*'."
    host_part = cleaned.lstrip(".")
    if not host_part or host_part.lower() in _LOCAL_INSECURE_HOSTS or _is_ip_literal(host_part):
        return "COOKIE_DOMAIN pada mode production harus berupa domain publik yang valid."
    return None


def _validate_production_cors_origins(origins: List[str]) -> Optional[str]:
    if not origins:
        return "CORS_ORIGINS tidak boleh kosong pada mode production."
    for origin in origins:
        candidate = (origin or "").strip()
        if not candidate or candidate == "*":
            return "CORS_ORIGINS tidak boleh kosong atau berisi wildcard '*' pada mode production."
        parsed = urlparse(candidate)
        hostname = (parsed.hostname or "").lower()
        if (
            parsed.scheme.lower() != "https"
            or not hostname
            or hostname in _LOCAL_INSECURE_HOSTS
            or (parsed.path not in ("", "/"))
            or parsed.query
            or parsed.fragment
        ):
            return "Seluruh CORS_ORIGINS pada mode production wajib memakai HTTPS domain resmi (bukan localhost/HTTP)."
    return None


def validate_security_config() -> None:
    """Validate security configuration at startup; fail fast in production on unsafe settings."""
    secret = (settings.SECRET_KEY or "").strip()
    is_weak_secret = secret in _PLACEHOLDER_SECRETS or len(secret) < _MIN_SECRET_KEY_LENGTH
    is_production = settings.APP_ENV.strip().lower() == "production"

    if not is_production:
        if is_weak_secret:
            logger.warning(
                "SECRET_KEY menggunakan nilai pengembangan atau panjang kurang dari %d karakter; ganti sebelum production.",
                _MIN_SECRET_KEY_LENGTH,
            )
        return

    errors: List[str] = []
    if is_weak_secret:
        errors.append(
            f"SECRET_KEY wajib dikonfigurasi minimal {_MIN_SECRET_KEY_LENGTH} karakter acak yang aman pada mode production."
        )
    if settings.DEBUG:
        errors.append("DEBUG wajib bernilai False pada mode production.")
    if settings.COOKIE_SECURE is False:
        errors.append("COOKIE_SECURE tidak boleh bernilai False pada mode production.")
    if settings.COOKIE_DOMAIN:
        domain_err = _validate_production_cookie_domain(settings.COOKIE_DOMAIN)
        if domain_err:
            errors.append(domain_err)

    cors_err = _validate_production_cors_origins(list(settings.CORS_ORIGINS or []))
    if cors_err:
        errors.append(cors_err)

    if not settings.RATE_LIMIT_ENABLED:
        errors.append("RATE_LIMIT_ENABLED wajib bernilai True pada mode production.")
    if settings.RATE_LIMIT_FAIL_OPEN:
        errors.append("RATE_LIMIT_FAIL_OPEN tidak diperbolehkan bernilai True pada mode production.")

    if settings.REDIS_URL:
        parsed_redis = urlparse(settings.REDIS_URL.strip())
        if parsed_redis.scheme.lower() not in {"redis", "rediss", "unix"} or (
            parsed_redis.scheme.lower() != "unix" and not parsed_redis.hostname
        ):
            errors.append("REDIS_URL harus menggunakan skema redis://, rediss://, atau unix:// yang valid.")

    if errors:
        raise RuntimeError("Konfigurasi keamanan production tidak valid: " + "; ".join(errors))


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
