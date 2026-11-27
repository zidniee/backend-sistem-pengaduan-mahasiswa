import asyncio
from datetime import datetime, timezone
import time
from typing import Any, Dict

from fastapi import APIRouter, status
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.core.config import settings
from app.core.logging import get_logger
import app.models.session as db_session

logger = get_logger(__name__)

root_health_router = APIRouter(tags=["System Health"])
v1_health_router = APIRouter(tags=["System Health"])


async def _ping_database() -> str:
    """Execute a real MySQL query and inspect the active session timezone."""
    async with db_session.AsyncSessionLocal() as session:
        ping_result = (await session.execute(text("SELECT 1"))).scalar_one()
        if ping_result != 1:
            raise RuntimeError("Unexpected database ping result")
        tz = (await session.execute(text("SELECT @@session.time_zone"))).scalar_one()
        return str(tz)


async def check_database_health() -> tuple[bool, Dict[str, Any]]:
    """Perform a bounded-timeout live connectivity check against MySQL."""
    started = time.perf_counter()
    try:
        tz = await asyncio.wait_for(
            _ping_database(),
            timeout=settings.HEALTHCHECK_DB_TIMEOUT_SECONDS,
        )
        latency_ms = round((time.perf_counter() - started) * 1000, 2)
        return True, {
            "status": "up",
            "latency_ms": latency_ms,
            "timezone": tz,
        }
    except Exception as exc:
        logger.warning(
            "Database health-check failed (%s)",
            type(exc).__name__,
        )
        return False, {
            "status": "down",
            "error": "Koneksi basis data gagal atau tidak merespons.",
        }


async def health_check_handler() -> JSONResponse:
    """Shared health-check endpoint inspecting application and database readiness."""
    db_ok, db_check = await check_database_health()
    payload = {
        "status": "healthy" if db_ok else "unhealthy",
        "service": settings.PROJECT_NAME,
        "environment": settings.APP_ENV,
        "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "checks": {
            "database": db_check,
        },
    }
    http_status = status.HTTP_200_OK if db_ok else status.HTTP_503_SERVICE_UNAVAILABLE
    return JSONResponse(status_code=http_status, content=payload)


root_health_router.add_api_route(
    "/health",
    health_check_handler,
    methods=["GET"],
    summary="Root System Health Check",
)
v1_health_router.add_api_route(
    "/health",
    health_check_handler,
    methods=["GET"],
    summary="API v1 System Health Check",
)
