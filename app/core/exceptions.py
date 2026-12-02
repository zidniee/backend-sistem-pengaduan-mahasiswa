import logging
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.response import error_response

logger = logging.getLogger(__name__)


# ===========================================================================
# 1. Base Application Exception
# ===========================================================================

class AppException(Exception):
    """Base exception class for all application domain exceptions."""

    def __init__(
        self,
        message: str = "Terjadi kesalahan pada aplikasi.",
        status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR,
        code: str = "INTERNAL_SERVER_ERROR",
        details: Optional[Any] = None,
        headers: Optional[Dict[str, str]] = None,
    ):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code
        self.details = details
        self.headers = headers


# ===========================================================================
# 2. Specific Domain & HTTP Exceptions
# ===========================================================================

class BadRequestException(AppException):
    """HTTP 400: Malformed request or business logic requirement not met."""

    def __init__(
        self,
        message: str = "Permintaan tidak valid.",
        code: str = "BAD_REQUEST",
        details: Optional[Any] = None,
    ):
        super().__init__(
            message=message,
            status_code=status.HTTP_400_BAD_REQUEST,
            code=code,
            details=details,
        )


class UnauthorizedException(AppException):
    """HTTP 401: Missing or invalid authentication token/credentials."""

    def __init__(
        self,
        message: str = "Sesi tidak ditemukan atau telah berakhir. Silakan login kembali.",
        code: str = "UNAUTHENTICATED",
        details: Optional[Any] = None,
        headers: Optional[Dict[str, str]] = None,
    ):
        super().__init__(
            message=message,
            status_code=status.HTTP_401_UNAUTHORIZED,
            code=code,
            details=details,
            headers=headers,
        )


class ForbiddenException(AppException):
    """HTTP 403: Authenticated user does not possess required role or ownership."""

    def __init__(
        self,
        message: str = "Akses ditolak. Anda tidak memiliki kewenangan untuk aksi ini.",
        code: str = "FORBIDDEN_ROLE",
        details: Optional[Any] = None,
    ):
        super().__init__(
            message=message,
            status_code=status.HTTP_403_FORBIDDEN,
            code=code,
            details=details,
        )


class NotFoundException(AppException):
    """HTTP 404: Requested resource (aspiration, user, category, ticket) not found."""

    def __init__(
        self,
        message: str = "Data tidak ditemukan.",
        code: str = "NOT_FOUND",
        details: Optional[Any] = None,
    ):
        super().__init__(
            message=message,
            status_code=status.HTTP_404_NOT_FOUND,
            code=code,
            details=details,
        )


class ConflictException(AppException):
    """HTTP 409: Conflict state, e.g., duplicate record or invalid state transition."""

    def __init__(
        self,
        message: str = "Terjadi konflik status atau duplikasi data.",
        code: str = "CONFLICT",
        details: Optional[Any] = None,
    ):
        super().__init__(
            message=message,
            status_code=status.HTTP_409_CONFLICT,
            code=code,
            details=details,
        )


class GoneException(AppException):
    """HTTP 410: Resource or access token has permanently expired (e.g. access code > 30d post-Selesai)."""

    def __init__(
        self,
        message: str = "Akses terhadap sumber daya ini telah kedaluwarsa.",
        code: str = "GONE",
        details: Optional[Any] = None,
    ):
        super().__init__(
            message=message,
            status_code=status.HTTP_410_GONE,
            code=code,
            details=details,
        )


class ValidationException(AppException):
    """HTTP 422: Custom business validation failures."""

    def __init__(
        self,
        message: str = "Validasi data input gagal.",
        code: str = "VALIDATION_ERROR",
        details: Optional[Any] = None,
    ):
        super().__init__(
            message=message,
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code=code,
            details=details,
        )


class RateLimitExceededException(AppException):
    """HTTP 429: Client exceeded request quota or brute-force threshold."""

    def __init__(
        self,
        message: str = "Terlalu banyak permintaan. Silakan coba lagi beberapa saat.",
        code: str = "RATE_LIMIT_EXCEEDED",
        details: Optional[Any] = None,
        retry_after_seconds: Optional[int] = None,
        headers: Optional[Dict[str, str]] = None,
    ):
        merged_headers = dict(headers) if headers else {}
        if retry_after_seconds is not None and "Retry-After" not in merged_headers:
            merged_headers["Retry-After"] = str(max(1, int(retry_after_seconds)))
        super().__init__(
            message=message,
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            code=code,
            details=details,
            headers=merged_headers or None,
        )


class FileUploadException(AppException):
    """HTTP 400/413/415: File exceeds size limit or invalid format/magic bytes."""

    def __init__(
        self,
        message: str = "Unggahan berkas lampiran tidak valid.",
        status_code: int = status.HTTP_400_BAD_REQUEST,
        code: str = "FILE_UPLOAD_ERROR",
        details: Optional[Any] = None,
    ):
        super().__init__(
            message=message,
            status_code=status_code,
            code=code,
            details=details,
        )


class MLModelInferenceException(AppException):
    """HTTP 500: Machine Learning pipeline / prediction failure."""

    def __init__(
        self,
        message: str = "Layanan klasifikasi Machine Learning mengalami kendala.",
        code: str = "ML_INFERENCE_ERROR",
        details: Optional[Any] = None,
    ):
        super().__init__(
            message=message,
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code=code,
            details=details,
        )


class DatabaseOperationException(AppException):
    """HTTP 500: General database transactional failure."""

    def __init__(
        self,
        message: str = "Terjadi kesalahan pada transaksi basis data.",
        code: str = "DATABASE_ERROR",
        details: Optional[Any] = None,
    ):
        super().__init__(
            message=message,
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code=code,
            details=details,
        )


class ServiceUnavailableException(AppException):
    """HTTP 503: Upstream security/infrastructure dependency unavailable (fail-closed)."""

    def __init__(
        self,
        message: str = "Layanan sementara tidak tersedia. Silakan coba beberapa saat lagi.",
        code: str = "SERVICE_UNAVAILABLE",
        details: Optional[Any] = None,
        headers: Optional[Dict[str, str]] = None,
    ):
        super().__init__(
            message=message,
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code=code,
            details=details,
            headers=headers,
        )


# ===========================================================================
# 3. Global Exception Handler Functions
# ===========================================================================

_HTTP_STATUS_CODE_MAP: Dict[int, tuple[str, str]] = {
    status.HTTP_400_BAD_REQUEST: ("BAD_REQUEST", "Permintaan tidak valid."),
    status.HTTP_401_UNAUTHORIZED: ("UNAUTHENTICATED", "Autentikasi diperlukan."),
    status.HTTP_403_FORBIDDEN: ("FORBIDDEN_ROLE", "Akses ditolak."),
    status.HTTP_404_NOT_FOUND: ("ROUTE_NOT_FOUND", "Endpoint atau sumber daya tidak ditemukan."),
    status.HTTP_405_METHOD_NOT_ALLOWED: ("METHOD_NOT_ALLOWED", "Metode HTTP tidak diizinkan."),
    status.HTTP_409_CONFLICT: ("CONFLICT", "Terjadi konflik data."),
    status.HTTP_410_GONE: ("GONE", "Akses terhadap sumber daya telah kedaluwarsa."),
    status.HTTP_413_CONTENT_TOO_LARGE: ("PAYLOAD_TOO_LARGE", "Ukuran permintaan melebihi batas."),
    status.HTTP_415_UNSUPPORTED_MEDIA_TYPE: ("UNSUPPORTED_MEDIA_TYPE", "Tipe media tidak didukung."),
    status.HTTP_429_TOO_MANY_REQUESTS: ("RATE_LIMIT_EXCEEDED", "Terlalu banyak permintaan."),
    status.HTTP_503_SERVICE_UNAVAILABLE: ("SERVICE_UNAVAILABLE", "Layanan sementara tidak tersedia."),
}


async def app_exception_handler(_: Request, exc: AppException) -> JSONResponse:
    """Handle all subclasses of AppException and return unified error format."""
    return error_response(
        message=exc.message,
        code=exc.code,
        status_code=exc.status_code,
        details=exc.details,
        headers=exc.headers,
    )


async def validation_exception_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    """Handle FastAPI/Pydantic validation errors with structured field details."""
    error_list: List[Dict[str, Any]] = []
    for err in exc.errors():
        loc = [str(x) for x in err.get("loc", []) if x not in ("body", "query", "path")]
        field_name = ".".join(loc) if loc else "general"
        error_list.append(
            {
                "field": field_name,
                "message": err.get("msg", "Input tidak valid"),
                "type": err.get("type", "value_error"),
            }
        )

    return error_response(
        message="Validasi data input gagal.",
        code="VALIDATION_ERROR",
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        details=error_list,
    )


async def starlette_http_exception_handler(_: Request, exc: StarletteHTTPException) -> JSONResponse:
    """Handle Starlette/FastAPI HTTPExceptions safely without leaking internals."""
    default_code, default_message = _HTTP_STATUS_CODE_MAP.get(
        exc.status_code,
        ("HTTP_ERROR", "Terjadi kesalahan HTTP pada permintaan."),
    )
    detail = exc.detail
    if isinstance(detail, str) and detail not in ("Not Found", "Method Not Allowed"):
        message = detail
        details = None
    elif isinstance(detail, (dict, list)):
        message = default_message
        details = detail
    else:
        message = default_message
        details = None

    return error_response(
        message=message,
        code=default_code,
        status_code=exc.status_code,
        details=details,
        headers=dict(exc.headers) if exc.headers else None,
    )


async def sqlalchemy_exception_handler(_: Request, exc: SQLAlchemyError) -> JSONResponse:
    """Handle database exceptions securely without leaking SQL or schema details."""
    logger.error("Database error occurred: %s", type(exc).__name__, exc_info=True)

    if isinstance(exc, IntegrityError):
        return error_response(
            message="Terjadi konflik data pada basis data (duplikasi atau pelanggaran relasi).",
            code="DATABASE_CONFLICT",
            status_code=status.HTTP_409_CONFLICT,
            details=None,
        )

    return error_response(
        message="Terjadi kesalahan pada transaksi basis data.",
        code="DATABASE_ERROR",
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        details=None,
    )


async def global_unhandled_exception_handler(_: Request, exc: Exception) -> JSONResponse:
    """Handle unexpected exceptions without ever exposing traceback to clients."""
    logger.critical("Unhandled server exception (%s)", type(exc).__name__, exc_info=True)
    return error_response(
        message="Terjadi kesalahan internal pada server.",
        code="INTERNAL_SERVER_ERROR",
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        details=None,
    )


# ===========================================================================
# 4. Registration Utility
# ===========================================================================

def register_exception_handlers(app: FastAPI) -> None:
    """Register all global exception handlers to the FastAPI application instance."""
    app.add_exception_handler(AppException, app_exception_handler)
    app.add_exception_handler(RequestValidationError, validation_exception_handler)
    app.add_exception_handler(StarletteHTTPException, starlette_http_exception_handler)
    app.add_exception_handler(SQLAlchemyError, sqlalchemy_exception_handler)
    app.add_exception_handler(Exception, global_unhandled_exception_handler)
