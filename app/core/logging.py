from contextvars import ContextVar
from datetime import datetime, timezone
import json
import logging
import re
import sys
from typing import Any, Dict, Iterable, Optional

from app.core.config import settings

# Request-scoped correlation context variables
request_id_ctx: ContextVar[Optional[str]] = ContextVar("request_id", default=None)
user_id_ctx: ContextVar[Optional[str]] = ContextVar("user_id", default=None)

REDACTED_PLACEHOLDER = "[REDACTED]"

_SENSITIVE_KEY_TERMS: tuple[str, ...] = (
    "password",
    "kata_sandi",
    "secret",
    "token",
    "authorization",
    "cookie",
    "set-cookie",
    "jwt",
    "whatsapp",
    "isi_rahasia",
    "api_key",
    "credential",
    "kode_akses",
    "access_code",
    "captcha",
    "email_pelapor",
    "nim_pelapor",
    "nama_pelapor",
    "ip_pengirim_hash",
    "isi_aspirasi",
)

_SENSITIVE_TEXT_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(Bearer\s+)[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE), r"\1[REDACTED]"),
    (
        re.compile(
            r"((?:password|kata_sandi|secret|secret_key|token|authorization|cookie|api_key|"
            r"kode_akses|kode_akses_hash|access_code|captcha_token|email_pelapor|"
            r"whatsapp_pelapor|nomor_whatsapp|nim_pelapor)\s*[:=]\s*)(?:\"[^\"]*\"|'[^']*'|[^\s,;]+)",
            re.IGNORECASE,
        ),
        r"\1[REDACTED]",
    ),
    (re.compile(r"\b[A-Za-z0-9._%+\-]+@student\.ums\.ac\.id\b", re.IGNORECASE), "[REDACTED_STUDENT_EMAIL]"),
    (re.compile(r"(mysql(?:\+\w+)?://)([^:@\s]+:[^@\s]*@)", re.IGNORECASE), r"\1[REDACTED]@"),
    (re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"), "[REDACTED_JWT]"),
    (re.compile(r"\$argon2(?:id|i|d)\$[^\s\"']+"), "[REDACTED_HASH]"),
    (re.compile(r"\$2[aby]\$\d{2}\$[./A-Za-z0-9]{50,}"), "[REDACTED_HASH]"),
)

_STRUCTURED_RECORD_FIELDS: tuple[str, ...] = (
    "method",
    "path",
    "status_code",
    "latency_ms",
    "client_ip",
)


def _is_sensitive_key(key: str) -> bool:
    lowered = key.lower()
    return any(term in lowered for term in _SENSITIVE_KEY_TERMS)


def redact_text(value: str) -> str:
    """Mask inline secrets, credentials, DSNs, and tokens in log text."""
    sanitized = value
    for pattern, replacement in _SENSITIVE_TEXT_PATTERNS:
        sanitized = pattern.sub(replacement, sanitized)
    return sanitized


def redact_value(value: Any) -> Any:
    """Recursively sanitize dicts, sequences, and strings before log emission."""
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, dict):
        return {
            k: (REDACTED_PLACEHOLDER if _is_sensitive_key(str(k)) else redact_value(v))
            for k, v in value.items()
        }
    if isinstance(value, tuple):
        return tuple(redact_value(item) for item in value)
    if isinstance(value, list):
        return [redact_value(item) for item in value]
    return value


class SensitiveDataFilter(logging.Filter):
    """Logging filter that strips sensitive values from log records."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact_text(record.msg)
        if record.args:
            record.args = redact_value(record.args)
        for field in list(record.__dict__.keys()):
            if _is_sensitive_key(field):
                record.__dict__[field] = REDACTED_PLACEHOLDER
        return True


class JsonFormatter(logging.Formatter):
    """Single-line JSON formatter with UTC timestamp and request correlation."""

    def format(self, record: logging.LogRecord) -> str:
        payload: Dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_text(record.getMessage()),
        }

        request_id = getattr(record, "request_id", None) or request_id_ctx.get()
        if request_id:
            payload["request_id"] = request_id

        user_id = getattr(record, "user_id", None) or user_id_ctx.get()
        if user_id:
            payload["user_id"] = user_id

        for field in _STRUCTURED_RECORD_FIELDS:
            val = getattr(record, field, None)
            if val is not None:
                payload[field] = redact_value(val)

        if record.exc_info:
            payload["exception"] = redact_text(self.formatException(record.exc_info))

        return json.dumps(payload, ensure_ascii=False, default=str)


def _resolve_log_level(level_name: Optional[str]) -> int:
    raw = (level_name or settings.LOG_LEVEL or "INFO").strip().upper()
    return getattr(logging, raw, logging.INFO)


def setup_logging(
    log_level: Optional[str] = None,
    stream: Any = None,
    extra_quiet_loggers: Iterable[str] = ("uvicorn.access",),
) -> logging.Logger:
    """Configure centralized JSON logging idempotently across application modules."""
    level = _resolve_log_level(log_level)
    root_logger = logging.getLogger()
    root_logger.setLevel(level)

    handler = logging.StreamHandler(stream or sys.stdout)
    handler.setLevel(level)
    handler.setFormatter(JsonFormatter())
    handler.addFilter(SensitiveDataFilter())

    root_logger.handlers.clear()
    root_logger.addHandler(handler)

    for logger_name in ("uvicorn", "uvicorn.error"):
        uv_logger = logging.getLogger(logger_name)
        uv_logger.handlers.clear()
        uv_logger.propagate = True
        uv_logger.setLevel(level)

    for quiet_name in extra_quiet_loggers:
        quiet_logger = logging.getLogger(quiet_name)
        quiet_logger.handlers.clear()
        quiet_logger.propagate = False
        quiet_logger.setLevel(logging.WARNING)

    sql_logger = logging.getLogger("sqlalchemy.engine")
    sql_logger.setLevel(logging.INFO if settings.DATABASE_ECHO else logging.WARNING)

    return root_logger


def get_logger(name: str) -> logging.Logger:
    """Return a module logger integrated with the centralized logging configuration."""
    return logging.getLogger(name)
