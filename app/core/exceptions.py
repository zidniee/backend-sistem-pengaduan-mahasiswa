import logging
from typing import Any, Dict, List, Optional, Union

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.config import settings
from app.core.response import error_response

logger = logging.getLogger(__name__)


# ===========================================================================
# 1. Base Application Exception
# ===========================================================================

class AppException(Exception):
    """Base exception class for all application domain exceptions."""

    def __init__(
        self,
        message: str = "An error occurred in application",
        status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR,
        errors: Optional[Any] = None,
    ):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.errors = errors


# ===========================================================================
# 2. Specific Domain & HTTP Exceptions
# ===========================================================================

class BadRequestException(AppException):
    """HTTP 400: Malformed request or business logic requirement not met."""

    def __init__(self, message: str = "Bad request", errors: Optional[Any] = None):
        super().__init__(message=message, status_code=status.HTTP_400_BAD_REQUEST, errors=errors)


class UnauthorizedException(AppException):
    """HTTP 401: Missing or invalid authentication token/credentials."""

    def __init__(self, message: str = "Unauthorized access", errors: Optional[Any] = None):
        super().__init__(message=message, status_code=status.HTTP_401_UNAUTHORIZED, errors=errors)


class ForbiddenException(AppException):
    """HTTP 403: Authenticated user does not possess required role/permission."""

    def __init__(self, message: str = "Forbidden. Access is denied", errors: Optional[Any] = None):
        super().__init__(message=message, status_code=status.HTTP_403_FORBIDDEN, errors=errors)


class NotFoundException(AppException):
    """HTTP 404: Requested resource (aspiration, user, category, ticket) not found."""

    def __init__(self, message: str = "Resource not found", errors: Optional[Any] = None):
        super().__init__(message=message, status_code=status.HTTP_404_NOT_FOUND, errors=errors)


class ConflictException(AppException):
    """HTTP 409: Conflict state, e.g., duplicate NIM, email, or invalid state transition."""

    def __init__(self, message: str = "Resource conflict", errors: Optional[Any] = None):
        super().__init__(message=message, status_code=status.HTTP_409_CONFLICT, errors=errors)


class ValidationException(AppException):
    """HTTP 422: Custom business validation failures."""

    def __init__(self, message: str = "Validation failed", errors: Optional[Any] = None):
        super().__init__(message=message, status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, errors=errors)


class RateLimitExceededException(AppException):
    """HTTP 429: User exceeded request quota or login lockout."""

    def __init__(self, message: str = "Too many requests. Please try again later", errors: Optional[Any] = None):
        super().__init__(message=message, status_code=status.HTTP_429_TOO_MANY_REQUESTS, errors=errors)


class FileUploadException(AppException):
    """HTTP 400 or 413: File exceeds size limit or invalid extension."""

    def __init__(
        self,
        message: str = "File upload failed",
        status_code: int = status.HTTP_400_BAD_REQUEST,
        errors: Optional[Any] = None,
    ):
        super().__init__(message=message, status_code=status_code, errors=errors)


class MLModelInferenceException(AppException):
    """HTTP 500: Machine Learning pipeline / prediction failure."""

    def __init__(self, message: str = "Machine learning inference service error", errors: Optional[Any] = None):
        super().__init__(message=message, status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, errors=errors)


class DatabaseOperationException(AppException):
    """HTTP 500: General database transactional failure."""

    def __init__(self, message: str = "Database operation failure", errors: Optional[Any] = None):
        super().__init__(message=message, status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, errors=errors)


# ===========================================================================
# 3. Global Exception Handler Functions
# ===========================================================================

async def app_exception_handler(_: Request, exc: AppException) -> JSONResponse:
    """Handles all subclasses of AppException and returns unified JSON format."""
    return error_response(
        message=exc.message,
        status_code=exc.status_code,
        errors=exc.errors,
    )


async def validation_exception_handler(_: Request, exc: RequestValidationError) -> JSONResponse:
    """Handles FastAPI/Pydantic validation errors and cleans up the error output."""
    error_list: List[Dict[str, Any]] = []
    for err in exc.errors():
        # Get field location path skipping 'body', 'query', etc.
        loc = [str(x) for x in err.get("loc", []) if x not in ("body", "query", "path")]
        field_name = ".".join(loc) if loc else "general"
        error_list.append({
            "field": field_name,
            "message": err.get("msg", "Invalid input"),
            "type": err.get("type", "value_error"),
        })

    return error_response(
        message="Validasi data input gagal",
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        errors=error_list,
    )


async def starlette_http_exception_handler(_: Request, exc: StarletteHTTPException) -> JSONResponse:
    """Handles default Starlette/FastAPI HTTPExceptions (e.g., 404 route not found, 405)."""
    detail = exc.detail
    message = detail if isinstance(detail, str) else "HTTP exception occurred"
    errors = detail if not isinstance(detail, str) else None

    return error_response(
        message=message,
        status_code=exc.status_code,
        errors=errors,
    )


async def sqlalchemy_exception_handler(_: Request, exc: SQLAlchemyError) -> JSONResponse:
    """Handles database exceptions securely to avoid leaking sensitive schema details."""
    logger.error("Database error occurred: %s", str(exc), exc_info=True)

    if isinstance(exc, IntegrityError):
        return error_response(
            message="Terjadi konflik data pada basis data (duplikasi entitas)",
            status_code=status.HTTP_409_CONFLICT,
            errors=str(exc.orig) if settings.DEBUG else None,
        )

    return error_response(
        message="Terjadi kesalahan pada transaksi basis data",
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        errors=str(exc) if settings.DEBUG else None,
    )


async def global_unhandled_exception_handler(_: Request, exc: Exception) -> JSONResponse:
    """Handles any unhandled exception (HTTP 500) and logs the stack trace."""
    logger.critical("Unhandled server exception: %s", str(exc), exc_info=True)
    return error_response(
        message="Terjadi kesalahan internal pada server",
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        errors=str(exc) if settings.DEBUG else None,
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
