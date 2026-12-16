from typing import Iterable

from fastapi import Request, status
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response

from app.core.config import settings


class MaintenanceModeMiddleware(BaseHTTPMiddleware):
    """Short-circuit non-health API requests with HTTP 503 when maintenance mode is active."""

    def __init__(
        self,
        app,
        exempt_paths: Iterable[str] | None = None,
    ) -> None:
        super().__init__(app)
        self.exempt_paths = set(
            exempt_paths
            if exempt_paths is not None
            else ("/health", f"{settings.API_V1_STR}/health")
        )

    async def dispatch(
        self,
        request: Request,
        call_next: RequestResponseEndpoint,
    ) -> Response:
        if not settings.MAINTENANCE_MODE:
            return await call_next(request)

        # Preserve CORS preflight and system health/readiness probes during maintenance.
        if request.method == "OPTIONS" or request.url.path in self.exempt_paths:
            return await call_next(request)

        retry_after = str(max(1, int(settings.MAINTENANCE_RETRY_AFTER_SECONDS)))
        message = (
            settings.MAINTENANCE_MESSAGE.strip()
            or "Layanan sedang dalam pemeliharaan berkala. Silakan coba kembali beberapa saat lagi."
        )
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={
                "error": message,
                "code": "MAINTENANCE_MODE",
                "details": None,
            },
            headers={
                "Retry-After": retry_after,
                "Cache-Control": "no-store",
            },
        )
