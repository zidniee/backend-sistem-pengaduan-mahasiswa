from typing import Iterable

from fastapi import status
from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.core.config import settings


class MaintenanceModeMiddleware:
    """Short-circuit non-health API requests with HTTP 503 when maintenance mode is active."""

    def __init__(
        self,
        app: ASGIApp,
        exempt_paths: Iterable[str] | None = None,
    ) -> None:
        self.app = app
        self.exempt_paths = set(
            exempt_paths
            if exempt_paths is not None
            else ("/health", f"{settings.API_V1_STR}/health")
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not settings.MAINTENANCE_MODE:
            await self.app(scope, receive, send)
            return

        method = scope.get("method", "GET")
        path = scope.get("path", "")
        # Preserve CORS preflight and system health/readiness probes during maintenance.
        if method == "OPTIONS" or path in self.exempt_paths:
            await self.app(scope, receive, send)
            return

        retry_after = str(max(1, int(settings.MAINTENANCE_RETRY_AFTER_SECONDS)))
        message = (
            settings.MAINTENANCE_MESSAGE.strip()
            or "Layanan sedang dalam pemeliharaan berkala. Silakan coba kembali beberapa saat lagi."
        )
        response = JSONResponse(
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
        await response(scope, receive, send)
