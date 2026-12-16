import asyncio
from datetime import datetime, timezone
import time
from typing import Any, Dict

from fastapi import APIRouter, status
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.core.config import settings
from app.core.logging import get_logger
from app.core.rate_limiter import RedisRateLimitStore, default_rate_limiter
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


async def check_redis_health() -> tuple[bool, Dict[str, Any]]:
    """Verify Redis rate-limit store connectivity when REDIS_URL is configured."""
    store = default_rate_limiter.store
    if isinstance(store, RedisRateLimitStore):
        redis_ok, info = await store.ping()
        if not redis_ok and store._is_fail_open_active():
            return True, {**info, "fail_open": True}
        return redis_ok, info
    return True, {"status": "disabled", "backend": "in_memory"}


def check_ml_health() -> Dict[str, Any]:
    """Return non-fatal ML pipeline readiness summary without exposing filesystem paths."""
    # Lazy import avoids circular initialization between app.core and app.modules.classification.ml
    from app.modules.classification import default_model_registry

    snapshot = default_model_registry.status_snapshot()
    return {
        "status": "ready" if snapshot.get("state") == "ready" else "degraded",
        "state": snapshot.get("state"),
        "model_version": snapshot.get("model_version"),
    }


async def health_check_handler() -> JSONResponse:
    """Shared health-check endpoint inspecting database, Redis, and ML readiness."""
    db_ok, db_check = await check_database_health()
    redis_ok, redis_check = await check_redis_health()
    ml_check = check_ml_health()
    is_healthy = db_ok and (redis_ok or not settings.RATE_LIMIT_ENABLED)
    payload = {
        "status": "healthy" if is_healthy else "unhealthy",
        "maintenance_mode": bool(settings.MAINTENANCE_MODE),
        "service": settings.PROJECT_NAME,
        "environment": settings.APP_ENV,
        "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "checks": {
            "database": db_check,
            "redis": redis_check,
            "ml_model": ml_check,
        },
    }
    http_status = status.HTTP_200_OK if is_healthy else status.HTTP_503_SERVICE_UNAVAILABLE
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
