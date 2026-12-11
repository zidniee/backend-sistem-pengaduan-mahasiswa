import math
from typing import Any, Dict, Generic, List, Optional, TypeVar
from fastapi import status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

# Generic Data Type for Pydantic Models
T = TypeVar("T")


class PaginationMeta(BaseModel):
    """Metadata schema for paginated responses."""
    page: int = Field(..., description="Current page number (1-indexed)")
    limit: int = Field(..., description="Number of items per page")
    total_items: int = Field(..., description="Total items across all pages")
    total_pages: int = Field(..., description="Total number of pages")
    has_next: bool = Field(..., description="Whether a next page exists")
    has_prev: bool = Field(..., description="Whether a previous page exists")


def build_pagination_meta(page: int, limit: int, total_items: int) -> PaginationMeta:
    """Build standardized pagination metadata (`total_pages = 0` when `total_items = 0`)."""
    safe_page = max(1, page)
    safe_limit = max(1, limit)
    total_pages = math.ceil(total_items / safe_limit) if total_items > 0 else 0
    return PaginationMeta(
        page=safe_page,
        limit=safe_limit,
        total_items=total_items,
        total_pages=total_pages,
        has_next=total_pages > 0 and safe_page < total_pages,
        has_prev=total_pages > 0 and safe_page > 1,
    )


class ApiResponse(BaseModel, Generic[T]):
    """Standard success API response schema for FastAPI endpoints."""
    success: bool = Field(True, description="Indicates request success status")
    status_code: int = Field(status.HTTP_200_OK, description="HTTP status code")
    message: str = Field("Success", description="User-friendly message")
    data: Optional[T] = Field(None, description="Response payload")


class PaginatedResponse(BaseModel, Generic[T]):
    """Standard paginated API response schema for FastAPI endpoints."""
    success: bool = Field(True, description="Indicates request success status")
    status_code: int = Field(status.HTTP_200_OK, description="HTTP status code")
    message: str = Field("Success", description="User-friendly message")
    data: List[T] = Field(default_factory=list, description="List of items for the current page")
    meta: PaginationMeta = Field(..., description="Pagination metadata")


class ApiErrorResponse(BaseModel):
    """Standard error API response schema aligned with requirement_api.md."""
    error: str = Field(..., description="Human-readable error message")
    code: str = Field(..., description="Machine-readable error code")
    details: Optional[Any] = Field(None, description="Optional structured validation or context details")


# ---------------------------------------------------------------------------
# Helper Response Factory Functions
# ---------------------------------------------------------------------------

def success_response(
    data: Any = None,
    message: str = "Success",
    status_code: int = status.HTTP_200_OK,
) -> JSONResponse:
    """Build a standard JSONResponse for successful operations."""
    payload = {
        "success": True,
        "status_code": status_code,
        "message": message,
        "data": data,
    }
    return JSONResponse(status_code=status_code, content=payload)


def paginated_response(
    items: List[Any],
    total_items: int,
    page: int = 1,
    limit: int = 10,
    message: str = "Success",
    status_code: int = status.HTTP_200_OK,
) -> JSONResponse:
    """Build a standard JSONResponse for paginated operations."""
    page = max(1, page)
    limit = max(1, limit)
    meta = build_pagination_meta(page, limit, total_items)

    payload = {
        "success": True,
        "status_code": status_code,
        "message": message,
        "data": items,
        "meta": meta.model_dump(),
    }
    return JSONResponse(status_code=status_code, content=payload)


def error_response(
    message: str = "Terjadi kesalahan pada permintaan.",
    code: str = "BAD_REQUEST",
    status_code: int = status.HTTP_400_BAD_REQUEST,
    details: Optional[Any] = None,
    headers: Optional[Dict[str, str]] = None,
) -> JSONResponse:
    """Build a standard JSONResponse for error operations matching requirement_api.md."""
    payload = {
        "error": message,
        "code": code,
        "details": details,
    }
    return JSONResponse(status_code=status_code, content=payload, headers=headers)
