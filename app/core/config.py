from functools import lru_cache
import os
from pathlib import Path
import ssl
from typing import Any, Dict, List, Literal, Optional, Tuple, Union
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import certifi
from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Root directory of the project
ROOT_DIR = Path(__file__).resolve().parent.parent.parent


def resolve_env_file_path() -> Path:
    """Resolve active env file path via optional ENV_FILE override, defaulting to ROOT_DIR/.env."""
    raw = os.getenv("ENV_FILE", "").strip()
    if not raw:
        return ROOT_DIR / ".env"
    candidate = Path(raw)
    return candidate if candidate.is_absolute() else (ROOT_DIR / candidate)


class Settings(BaseSettings):
    """Application settings loaded from environment variables (.env or ENV_FILE).
    Configured specifically for Sistem Manajemen Aspirasi Mahasiswa DPM UMS.
    """

    model_config = SettingsConfigDict(
        env_file=resolve_env_file_path(),
        env_file_encoding="utf-8",
        case_sensitive=False,
        populate_by_name=True,
        extra="ignore",
    )

    # General & Organization Identity
    PROJECT_NAME: str = "Sistem Manajemen Aspirasi Mahasiswa DPM UMS"
    ORG_NAME: str = "Dewan Perwakilan Mahasiswa UMS - Komisi I Advokasi dan Pengawasan"
    APP_ENV: str = "development"
    DEBUG: bool = True
    APP_HOST: str = "127.0.0.1"
    APP_PORT: int = 8000

    # API Documentation URLs
    API_V1_STR: str = "/api/v1"
    DOCS_URL: str = "/docs"
    REDOCS_URL: str = "/redoc"
    OPENAPI_URL: str = "/openapi.json"

    # Database Configuration (MySQL Asynchronous with asyncmy)
    DB_HOST: str = "localhost"
    DB_PORT: int = 3306
    DB_USER: str = "root"
    DB_PASSWORD: str = ""
    DB_NAME: str = "db_pengaduan_aspirasi"
    DATABASE_URL: Optional[str] = None
    TEST_DATABASE_URL: Optional[str] = None
    DATABASE_ECHO: bool = False
    DB_SSL_MODE: Optional[str] = None
    DB_SSL_CA: Optional[str] = None

    @staticmethod
    def _ensure_charset(url: str) -> str:
        """Append charset=utf8mb4 query parameter if missing."""
        if "charset=" in url:
            return url
        separator = "&" if "?" in url else "?"
        return f"{url}{separator}charset=utf8mb4"

    @classmethod
    def _normalize_async_mysql_url(cls, raw_url: str) -> str:
        """Normalize MySQL URL dialects to mysql+asyncmy:// with utf8mb4 charset."""
        url = raw_url.strip()
        if url.startswith("mysql://"):
            url = url.replace("mysql://", "mysql+asyncmy://", 1)
        elif url.startswith("mysql+pymysql://"):
            url = url.replace("mysql+pymysql://", "mysql+asyncmy://", 1)
        return cls._ensure_charset(url)

    @field_validator("DATABASE_URL", mode="before")
    @classmethod
    def assemble_database_url(cls, v: Optional[str], info) -> str:
        """Assemble asynchronous DATABASE_URL from components if not explicitly provided,
        and normalize dialects to mysql+asyncmy://.
        """
        if isinstance(v, str) and v.strip():
            return cls._normalize_async_mysql_url(v)

        data = info.data
        user = data.get("DB_USER", "root")
        password = data.get("DB_PASSWORD", "")
        host = data.get("DB_HOST", "localhost")
        port = data.get("DB_PORT", 3306)
        name = data.get("DB_NAME", "db_pengaduan_aspirasi")
        return f"mysql+asyncmy://{user}:{password}@{host}:{port}/{name}?charset=utf8mb4"

    @field_validator("TEST_DATABASE_URL", mode="before")
    @classmethod
    def normalize_test_database_url(cls, v: Optional[str]) -> Optional[str]:
        """Normalize optional isolated TEST_DATABASE_URL without ever falling back to dev DB."""
        if not isinstance(v, str) or not v.strip():
            return None
        return cls._normalize_async_mysql_url(v)

    @property
    def sync_database_url(self) -> str:
        """Returns synchronous PyMySQL URL specifically for sync operations like Alembic."""
        if self.DATABASE_URL:
            url = self.DATABASE_URL
            if url.startswith("mysql+asyncmy://"):
                url = url.replace("mysql+asyncmy://", "mysql+pymysql://", 1)
            elif url.startswith("mysql://"):
                url = url.replace("mysql://", "mysql+pymysql://", 1)
            return self._ensure_charset(url)
        return f"mysql+pymysql://{self.DB_USER}:{self.DB_PASSWORD}@{self.DB_HOST}:{self.DB_PORT}/{self.DB_NAME}?charset=utf8mb4"

    # JWT / Security Settings
    SECRET_KEY: str = Field(
        default="super-secret-key-change-in-production",
        validation_alias=AliasChoices("SECRET_KEY", "JWT_SECRET_KEY"),
    )
    ALGORITHM: str = Field(
        default="HS256",
        validation_alias=AliasChoices("ALGORITHM", "JWT_ALGORITHM"),
    )
    ACCESS_TOKEN_EXPIRE_MINUTES: int = Field(
        default=60,
        validation_alias=AliasChoices("ACCESS_TOKEN_EXPIRE_MINUTES", "JWT_ACCESS_TOKEN_EXPIRE_MINUTES"),
    )

    # Cookie, Session & CSRF Settings (HttpOnly Cookie Authentication)
    ACCESS_COOKIE_NAME: str = "dpm_ums_session"
    REFRESH_COOKIE_NAME: str = "dpm_ums_refresh"
    CSRF_COOKIE_NAME: str = "dpm_ums_csrf"
    CSRF_HEADER_NAME: str = "X-CSRF-Token"
    COOKIE_DOMAIN: Optional[str] = None
    ACCESS_COOKIE_PATH: str = "/"
    REFRESH_COOKIE_PATH: str = "/api/v1/auth"
    CSRF_COOKIE_PATH: str = "/"
    COOKIE_SAMESITE: Literal["lax", "strict", "none"] = "lax"
    COOKIE_SECURE: Optional[bool] = None
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    REMEMBER_REFRESH_TOKEN_EXPIRE_DAYS: int = 14

    @field_validator("COOKIE_DOMAIN", mode="before")
    @classmethod
    def normalize_cookie_domain(cls, v: Optional[str]) -> Optional[str]:
        if isinstance(v, str):
            cleaned = v.strip()
            return cleaned or None
        return v

    @field_validator("COOKIE_SAMESITE", mode="before")
    @classmethod
    def normalize_cookie_samesite(cls, v: str) -> str:
        cleaned = (v or "lax").strip().lower()
        if cleaned not in {"lax", "strict", "none"}:
            raise ValueError("COOKIE_SAMESITE harus bernilai 'lax', 'strict', atau 'none'.")
        return cleaned

    @field_validator("COOKIE_SECURE", mode="before")
    @classmethod
    def parse_optional_cookie_secure(cls, v: Union[bool, str, None]) -> Optional[bool]:
        if v is None or isinstance(v, bool):
            return v
        if isinstance(v, str):
            cleaned = v.strip().lower()
            if not cleaned:
                return None
            if cleaned in {"1", "true", "yes", "on"}:
                return True
            if cleaned in {"0", "false", "no", "off"}:
                return False
        raise ValueError("COOKIE_SECURE harus berupa boolean atau kosong.")

    def resolve_cookie_security(self, request_is_https: bool = False) -> tuple[bool, Literal["lax", "strict", "none"]]:
        """Resolve effective Secure and SameSite cookie flags consistently."""
        samesite: Literal["lax", "strict", "none"] = self.COOKIE_SAMESITE
        is_prod = self.APP_ENV.strip().lower() == "production"
        if samesite == "none" or is_prod or request_is_https:
            return True, samesite
        if self.COOKIE_SECURE is not None:
            return self.COOKIE_SECURE, samesite
        return False, samesite

    # Machine Learning / NLP Pipeline Models (Linear SVM + TF-IDF)
    # Rekomendasi klasifikasi: Kategori, Prioritas/Urgensi, dan Unit Tujuan
    ML_ARTIFACTS_DIR: Path = ROOT_DIR / "app" / "modules" / "classification" / "artifacts"
    ML_PIPELINE_PATH: str = "app/modules/classification/artifacts/model_result/pipeline_aspirasi_ums.joblib"
    ML_MANIFEST_PATH: str = "app/modules/classification/artifacts/manifest.json"
    TFIDF_PATH: str = "app/modules/classification/artifacts/tfidf_vectorizer.joblib"
    MODEL_CATEGORY_PATH: str = "app/modules/classification/artifacts/svm_kategori.joblib"
    MODEL_PRIORITY_PATH: str = "app/modules/classification/artifacts/svm_prioritas.joblib"
    MODEL_TARGET_UNIT_PATH: str = "app/modules/classification/artifacts/svm_unit_tujuan.joblib"
    ML_ENABLE_TARGET_UNIT: bool = True
    ML_VERIFY_CHECKSUMS: bool = True

    # File Storage & Attachments (Lampiran Pengaduan & Bukti Tindak Lanjut)
    UPLOAD_DIR: Path = ROOT_DIR / "uploads"
    MAX_UPLOAD_SIZE_MB: int = 5
    ALLOWED_EXTENSIONS: Union[List[str], str] = ["jpg", "jpeg", "png", "webp", "pdf"]

    # Reporting & Export Limits and Private Storage Retention
    REPORT_EXPORT_TTL_HOURS: int = 24
    REPORT_MAX_ROWS_TABULAR: int = 5000
    REPORT_MAX_ROWS_PDF: int = 1000
    REPORT_FETCH_BATCH_SIZE: int = 500

    @field_validator("ALLOWED_EXTENSIONS", mode="before")
    @classmethod
    def parse_allowed_extensions(cls, v: Union[List[str], str]) -> List[str]:
        """Parse comma-separated extensions string to list."""
        if isinstance(v, str):
            return [ext.strip().lower().lstrip(".") for ext in v.split(",") if ext.strip()]
        return [ext.lower().lstrip(".") for ext in v]

    # CORS Settings
    CORS_ORIGINS: Union[List[str], str] = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ]

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def parse_cors_origins(cls, v: Union[List[str], str]) -> List[str]:
        """Parse comma-separated string to list."""
        if isinstance(v, str):
            return [i.strip() for i in v.split(",") if i.strip()]
        return v

    # Rate Limiting & Security
    RATE_LIMIT_ENABLED: bool = True
    RATE_LIMIT: str = "60/minute"
    RATE_LIMIT_LOGIN: str = "5/minute"
    RATE_LIMIT_LOGIN_IP: str = "30/minute"
    RATE_LIMIT_PUBLIC_SUBMIT: str = "5/15minute"
    RATE_LIMIT_PUBLIC_TRACK: str = "30/minute"
    RATE_LIMIT_PUBLIC_TRACK_TICKET: str = "10/15minute"
    REDIS_URL: Optional[str] = None
    RATE_LIMIT_KEY_PREFIX: str = "dpm_ums:rl:"
    RATE_LIMIT_REDIS_TIMEOUT_SECONDS: float = 1.5
    RATE_LIMIT_FAIL_OPEN: bool = False
    TRUSTED_PROXY_HEADERS: bool = False
    LOGIN_ATTEMPT_LIMIT: int = 5
    LOGIN_LOCKOUT_TIME: int = 15  # minutes

    # Aspiration Security: Dedicated HMAC Peppers, Access Code Expiry & CAPTCHA (Phase 2.2.0)
    ACCESS_CODE_HASH_SECRET: Optional[str] = None
    IP_HASH_SECRET: Optional[str] = None
    ACCESS_CODE_GRACE_DAYS: int = 30
    CAPTCHA_ENABLED: bool = True
    CAPTCHA_PROVIDER: str = "turnstile"
    CAPTCHA_SECRET_KEY: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("CAPTCHA_SECRET_KEY", "TURNSTILE_SECRET_KEY"),
    )
    CAPTCHA_VERIFY_URL: str = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
    CAPTCHA_TIMEOUT_SECONDS: float = 5.0

    @field_validator("REDIS_URL", mode="before")
    @classmethod
    def normalize_redis_url(cls, v: Optional[str]) -> Optional[str]:
        if isinstance(v, str):
            cleaned = v.strip()
            return cleaned or None
        return v

    # Health Check
    HEALTHCHECK_DB_TIMEOUT_SECONDS: float = 3.0

    # Mail Settings (Optional)
    MAIL_SERVER: str = "localhost"
    MAIL_PORT: int = 587
    MAIL_USERNAME: Optional[str] = None
    MAIL_PASSWORD: Optional[str] = None
    MAIL_FROM: str = "noreply@ums.ac.id"

    # Logging & Scheduled Maintenance Mode
    LOG_LEVEL: str = "INFO"
    MAINTENANCE_MODE: bool = False
    MAINTENANCE_MESSAGE: str = (
        "Layanan sedang dalam pemeliharaan berkala. Silakan coba kembali beberapa saat lagi."
    )
    MAINTENANCE_RETRY_AFTER_SECONDS: int = 300

    # Development / Testing Initial Seed Accounts (never active in production)
    SEED_COORDINATOR_NAME: str = "Muhammad Rafli Pratama"
    SEED_COORDINATOR_EMAIL: Optional[str] = None
    SEED_COORDINATOR_NIM: str = "C100230042"
    SEED_COORDINATOR_PASSWORD: Optional[str] = None

    SEED_MEMBER_NAME: str = "Nadia Rahmawati"
    SEED_MEMBER_EMAIL: Optional[str] = None
    SEED_MEMBER_NIM: str = "A510230089"
    SEED_MEMBER_PASSWORD: Optional[str] = None

    SEED_STUDENT_NAME: str = "Dimas Pratama"
    SEED_STUDENT_EMAIL: Optional[str] = None
    SEED_STUDENT_NIM: str = "L200230118"
    SEED_STUDENT_PASSWORD: Optional[str] = None


@lru_cache()
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()


# Global settings instance for convenient direct import
settings: Settings = get_settings()


_MYSQL_SSL_QUERY_KEYS = frozenset(
    {"ssl", "ssl_mode", "ssl-mode", "ssl_ca", "ssl_verify_cert", "ssl_verify_identity"}
)


def prepare_async_mysql_engine_target(
    raw_url: Optional[str],
    *,
    ssl_mode: Optional[str] = None,
    ssl_ca: Optional[str] = None,
) -> Tuple[str, Dict[str, Any]]:
    """Normalize asyncmy driver, strip unsupported SSL query params, and build an SSLContext when TLS is enabled."""
    cleaned_url = (raw_url or "").strip().strip("'\"")
    if not cleaned_url:
        return "", {}

    parts = urlsplit(cleaned_url)
    scheme = parts.scheme.lower()
    if scheme in {"mysql", "mysql+pymysql"}:
        scheme = "mysql+asyncmy"
    query_ssl_mode = ""
    query_ssl_flag = ""
    query_ssl_ca = ""
    kept_params: list[tuple[str, str]] = []

    for key, val in parse_qsl(parts.query, keep_blank_values=True):
        lowered = key.strip().lower()
        if lowered in _MYSQL_SSL_QUERY_KEYS:
            if lowered in {"ssl_mode", "ssl-mode"} and val.strip():
                query_ssl_mode = val.strip().lower()
            elif lowered == "ssl" and val.strip():
                query_ssl_flag = val.strip().lower()
            elif lowered == "ssl_ca" and val.strip():
                query_ssl_ca = val.strip()
            continue
        kept_params.append((key, val))

    if not any(k.lower() == "charset" for k, _ in kept_params):
        kept_params.append(("charset", "utf8mb4"))

    normalized_url = urlunsplit(
        (scheme, parts.netloc, parts.path, urlencode(kept_params), parts.fragment)
    )

    explicit_mode = (ssl_mode or "").strip().lower()
    effective_mode = explicit_mode or query_ssl_mode
    if not effective_mode:
        if query_ssl_flag in {"1", "true", "yes", "on", "required", "require"}:
            effective_mode = "verify_identity"
        elif query_ssl_flag in {"0", "false", "no", "off", "disabled", "disable"}:
            effective_mode = "disabled"
        elif (parts.hostname or "").lower().endswith(".tidbcloud.com"):
            effective_mode = "verify_identity"

    if not effective_mode or effective_mode in {"disabled", "disable", "false", "0", "off", "none"}:
        return normalized_url, {}

    explicit_ca = (ssl_ca or "").strip().strip("'\"")
    effective_cadata: Optional[str] = None
    if explicit_ca:
        if "-----BEGIN " in explicit_ca:
            effective_cadata = explicit_ca.replace("\\n", "\n")
            effective_ca = None
        elif Path(explicit_ca).is_file():
            effective_ca = explicit_ca
        else:
            effective_ca = certifi.where()
    elif query_ssl_ca and Path(query_ssl_ca).is_file():
        effective_ca = query_ssl_ca
    else:
        effective_ca = certifi.where()

    if effective_mode in {"required", "require"}:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        return normalized_url, {"ssl": ctx}

    if effective_mode == "verify_ca":
        ctx = ssl.create_default_context(cafile=effective_ca, cadata=effective_cadata)
        ctx.check_hostname = False
        return normalized_url, {"ssl": ctx}

    if effective_mode in {"verify_identity", "true", "1", "yes", "on"}:
        ctx = ssl.create_default_context(cafile=effective_ca, cadata=effective_cadata)
        return normalized_url, {"ssl": ctx}

    raise ValueError(
        f"DB_SSL_MODE tidak dikenali: {effective_mode!r}. "
        "Gunakan salah satu dari: disabled, required, verify_ca, verify_identity."
    )
