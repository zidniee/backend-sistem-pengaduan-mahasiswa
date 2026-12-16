from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import ipaddress
import re
import secrets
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
_TEST_TURNSTILE_DUMMY_SECRETS = {
    "1x0000000000000000000000000000000aa",
    "2x0000000000000000000000000000000aa",
    "3x0000000000000000000000000000000aa",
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


def _resolve_hmac_pepper(explicit_secret: Optional[str], domain_tag: str) -> bytes:
    """Resolve dedicated HMAC pepper, falling back to a domain-separated key outside production."""
    cleaned = (explicit_secret or "").strip()
    if cleaned:
        return cleaned.encode("utf-8")
    if settings.APP_ENV.strip().lower() == "production":
        raise RuntimeError(
            f"Secret HMAC wajib dikonfigurasi terpisah untuk domain {domain_tag!r} pada mode production."
        )
    fallback_seed = (settings.SECRET_KEY or "dpm-ums-dev-fallback").encode("utf-8")
    return hmac.new(fallback_seed, domain_tag.encode("utf-8"), hashlib.sha256).digest()


def generate_access_code() -> str:
    """Generate a high-entropy (>=128-bit) URL-safe random tracking access code."""
    return secrets.token_urlsafe(18)


def hash_access_code(raw_code: str) -> str:
    """Compute a 64-char hex HMAC-SHA256 digest of a tracking access code using dedicated pepper."""
    if not isinstance(raw_code, str) or not raw_code.strip():
        raise ValueError("Kode akses tidak boleh kosong.")
    pepper = _resolve_hmac_pepper(
        settings.ACCESS_CODE_HASH_SECRET,
        "dpm-ums:access-code-hmac:v1",
    )
    return hmac.new(pepper, raw_code.strip().encode("utf-8"), hashlib.sha256).hexdigest()


def verify_access_code(raw_code: str, stored_hash: Optional[str]) -> bool:
    """Verify plaintext tracking access code against stored HMAC-SHA256 hash in constant time."""
    if not isinstance(raw_code, str) or not raw_code.strip():
        return False
    candidate = hash_access_code(raw_code)
    if not isinstance(stored_hash, str) or len(stored_hash) != 64:
        # Constant-time dummy comparison when target hash is absent (anti-timing-oracle)
        constant_time_compare(candidate, "0" * 64)
        return False
    return constant_time_compare(candidate, stored_hash)


def hash_client_ip(client_ip: Optional[str]) -> Optional[str]:
    """Compute a 64-char hex HMAC-SHA256 hash of client IP using dedicated IP_HASH_SECRET."""
    cleaned = (client_ip or "").strip()
    if not cleaned:
        return None
    pepper = _resolve_hmac_pepper(
        settings.IP_HASH_SECRET,
        "dpm-ums:client-ip-hmac:v1",
    )
    return hmac.new(pepper, cleaned.encode("utf-8"), hashlib.sha256).hexdigest()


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


_TEMPLATE_PLACEHOLDER_PATTERN = re.compile(
    r"(?:<(?:change_me|external)[a-z0-9_]*>|external_db_host|external_redis_host|change_me_[a-z0-9_]+)",
    re.IGNORECASE,
)


def _contains_template_placeholder(value: Optional[str]) -> bool:
    if not isinstance(value, str):
        return False
    return bool(_TEMPLATE_PLACEHOLDER_PATTERN.search(value))


def _is_weak_or_placeholder_secret(value: Optional[str]) -> bool:
    cleaned = (value or "").strip()
    return (
        not cleaned
        or cleaned.lower() in _PLACEHOLDER_SECRETS
        or _contains_template_placeholder(cleaned)
        or len(cleaned) < _MIN_SECRET_KEY_LENGTH
    )


def _validate_production_database_config() -> Optional[str]:
    db_url = (settings.DATABASE_URL or "").strip()
    if not db_url:
        return "DATABASE_URL wajib dikonfigurasi pada mode production."
    if _contains_template_placeholder(db_url):
        return "DATABASE_URL masih berisi placeholder template yang belum diganti pada mode production."
    parsed = urlparse(db_url)
    if not parsed.hostname:
        return "DATABASE_URL wajib mencantumkan hostname database yang valid pada mode production."
    db_name = (parsed.path or "").lstrip("/").strip().lower()
    if not db_name:
        return "Nama database pada DATABASE_URL wajib diisi pada mode production."
    if db_name.endswith("_test") or db_name.endswith("_pytest") or db_name.startswith("test_db_"):
        return "DATABASE_URL pada mode production tidak boleh mengarah ke database pengujian."
    return None


def _validate_staging_cors_origins(origins: List[str]) -> Optional[str]:
    if not origins:
        return "CORS_ORIGINS tidak boleh kosong pada mode staging."
    for origin in origins:
        candidate = (origin or "").strip()
        if not candidate or candidate == "*":
            return "CORS_ORIGINS tidak boleh kosong atau berisi wildcard '*' pada mode staging."
        parsed = urlparse(candidate)
        hostname = (parsed.hostname or "").lower()
        if (
            parsed.scheme.lower() not in {"http", "https"}
            or not hostname
            or (parsed.path not in ("", "/"))
            or parsed.query
            or parsed.fragment
        ):
            return "Seluruh CORS_ORIGINS pada mode staging wajib berupa origin HTTP/HTTPS yang valid tanpa wildcard atau path."
    return None


def validate_security_config() -> None:
    """Validate security configuration at startup; fail fast in staging and production on unsafe settings."""
    secret = (settings.SECRET_KEY or "").strip()
    is_weak_secret = _is_weak_or_placeholder_secret(secret)
    env_mode = settings.APP_ENV.strip().lower()
    is_production = env_mode == "production"
    is_staging = env_mode == "staging"

    if not is_production and not is_staging:
        if is_weak_secret:
            logger.warning(
                "SECRET_KEY menggunakan nilai pengembangan atau panjang kurang dari %d karakter; ganti sebelum production.",
                _MIN_SECRET_KEY_LENGTH,
            )
        return

    mode_label = "production" if is_production else "staging"
    errors: List[str] = []
    if is_weak_secret:
        errors.append(
            f"SECRET_KEY wajib dikonfigurasi minimal {_MIN_SECRET_KEY_LENGTH} karakter acak yang aman pada mode {mode_label}."
        )

    access_hmac = (settings.ACCESS_CODE_HASH_SECRET or "").strip()
    if _is_weak_or_placeholder_secret(access_hmac):
        errors.append(
            f"ACCESS_CODE_HASH_SECRET wajib dikonfigurasi minimal {_MIN_SECRET_KEY_LENGTH} karakter acak pada mode {mode_label}."
        )
    elif access_hmac == secret:
        errors.append(
            f"ACCESS_CODE_HASH_SECRET tidak boleh identik dengan SECRET_KEY pada mode {mode_label}."
        )

    ip_hmac = (settings.IP_HASH_SECRET or "").strip()
    if _is_weak_or_placeholder_secret(ip_hmac):
        errors.append(
            f"IP_HASH_SECRET wajib dikonfigurasi minimal {_MIN_SECRET_KEY_LENGTH} karakter acak pada mode {mode_label}."
        )
    elif ip_hmac == secret:
        errors.append(
            f"IP_HASH_SECRET tidak boleh identik dengan SECRET_KEY pada mode {mode_label}."
        )

    if settings.DEBUG:
        errors.append(f"DEBUG wajib bernilai False pada mode {mode_label}.")
    if settings.ACCESS_TOKEN_EXPIRE_MINUTES < 1 or settings.REFRESH_TOKEN_EXPIRE_DAYS < 1:
        errors.append(
            f"Masa berlaku token sesi dan refresh token wajib minimal 1 unit pada mode {mode_label}."
        )

    if is_production:
        if settings.COOKIE_SECURE is False:
            errors.append("COOKIE_SECURE tidak boleh bernilai False pada mode production.")
        if settings.COOKIE_DOMAIN:
            domain_err = _validate_production_cookie_domain(settings.COOKIE_DOMAIN)
            if domain_err:
                errors.append(domain_err)
        cors_err = _validate_production_cors_origins(list(settings.CORS_ORIGINS or []))
        if cors_err:
            errors.append(cors_err)
    else:
        cors_err = _validate_staging_cors_origins(list(settings.CORS_ORIGINS or []))
        if cors_err:
            errors.append(cors_err)

    db_err = _validate_production_database_config()
    if db_err:
        errors.append(
            db_err if is_production else db_err.replace("mode production", "mode staging")
        )

    if not settings.CAPTCHA_ENABLED:
        errors.append(f"CAPTCHA_ENABLED wajib bernilai True pada mode {mode_label}.")
    else:
        captcha_secret = (settings.CAPTCHA_SECRET_KEY or "").strip()
        if (
            not captcha_secret
            or captcha_secret.lower() in _PLACEHOLDER_SECRETS
            or _contains_template_placeholder(captcha_secret)
        ):
            errors.append(
                f"CAPTCHA_SECRET_KEY wajib dikonfigurasi pada mode {mode_label}."
            )
        elif is_production and captcha_secret.lower() in _TEST_TURNSTILE_DUMMY_SECRETS:
            errors.append(
                "CAPTCHA_SECRET_KEY wajib dikonfigurasi dengan kunci secret Turnstile produksi yang valid pada mode production."
            )

    if not settings.RATE_LIMIT_ENABLED:
        errors.append(f"RATE_LIMIT_ENABLED wajib bernilai True pada mode {mode_label}.")
    if settings.RATE_LIMIT_FAIL_OPEN:
        errors.append(f"RATE_LIMIT_FAIL_OPEN tidak diperbolehkan bernilai True pada mode {mode_label}.")

    redis_url = (settings.REDIS_URL or "").strip()
    if not redis_url:
        if settings.RATE_LIMIT_ENABLED:
            errors.append(
                f"REDIS_URL wajib dikonfigurasi pada mode {mode_label} ketika RATE_LIMIT_ENABLED aktif."
            )
    else:
        if _contains_template_placeholder(redis_url):
            errors.append(
                f"REDIS_URL masih berisi placeholder template yang belum diganti pada mode {mode_label}."
            )
        else:
            parsed_redis = urlparse(redis_url)
            if parsed_redis.scheme.lower() not in {"redis", "rediss", "unix"} or (
                parsed_redis.scheme.lower() != "unix" and not parsed_redis.hostname
            ):
                errors.append("REDIS_URL harus menggunakan skema redis://, rediss://, atau unix:// yang valid.")

    if errors:
        raise RuntimeError(f"Konfigurasi keamanan {mode_label} tidak valid: " + "; ".join(errors))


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
