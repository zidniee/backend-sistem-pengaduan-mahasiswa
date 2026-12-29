from contextlib import asynccontextmanager
import re
import time
from typing import AsyncIterator
import uuid

from fastapi import APIRouter, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import settings
from app.core.exceptions import register_exception_handlers
from app.core.health import root_health_router, v1_health_router
from app.core.logging import get_logger, request_id_ctx, setup_logging, user_id_ctx
from app.core.maintenance import MaintenanceModeMiddleware
from app.core.rate_limiter import (
    RateLimitMiddleware,
    default_rate_limiter,
    extract_client_ip,
)
from app.core.security import validate_security_config
from app.models.registry import register_all_models
from app.models.session import engine
from app.modules.advocacy import advocacy_router
from app.modules.aspirations import aspirations_router
from app.modules.auth import auth_router
from app.modules.classification import classification_router, default_model_registry
from app.modules.dashboard import dashboard_router
from app.modules.master import master_router
from app.modules.reports import reports_router
from app.modules.users import users_router
from app.modules.workflow import workflow_router

register_all_models()

logger = get_logger(__name__)

_SAFE_REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_PRIVACY_MASKED_IP_PREFIXES: tuple[str, ...] = ("/api/v1/public/aspirations",)


def _resolve_logged_client_ip(request: Request) -> str | None:
    """Avoid logging raw reporter IP addresses on public aspiration submission/tracking paths."""
    path = request.url.path or ""
    if any(path == prefix or path.startswith(f"{prefix}/") for prefix in _PRIVACY_MASKED_IP_PREFIXES):
        return None
    return extract_client_ip(request)


def _resolve_request_id(raw_header: str | None) -> str:
    if raw_header and _SAFE_REQUEST_ID_PATTERN.match(raw_header.strip()):
        return raw_header.strip()
    return uuid.uuid4().hex


class RequestContextLoggingMiddleware:
    """Bind X-Request-ID context and emit structured JSON request logs via pure ASGI."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        req_headers = Headers(scope=scope)
        request_id = _resolve_request_id(req_headers.get("x-request-id"))
        req_token = request_id_ctx.set(request_id)
        usr_token = user_id_ctx.set(None)
        started = time.perf_counter()
        status_code = 500
        request = Request(scope)

        async def send_wrapper(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = int(message["status"])
                resp_headers = MutableHeaders(scope=message)
                resp_headers["X-Request-ID"] = request_id
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        except Exception:
            latency_ms = round((time.perf_counter() - started) * 1000, 2)
            logger.error(
                "Unhandled request failure",
                extra={
                    "method": scope.get("method", "GET"),
                    "path": scope.get("path", ""),
                    "status_code": 500,
                    "latency_ms": latency_ms,
                    "client_ip": _resolve_logged_client_ip(request),
                },
            )
            raise
        else:
            latency_ms = round((time.perf_counter() - started) * 1000, 2)
            logger.info(
                "Request completed",
                extra={
                    "method": scope.get("method", "GET"),
                    "path": scope.get("path", ""),
                    "status_code": status_code,
                    "latency_ms": latency_ms,
                    "client_ip": _resolve_logged_client_ip(request),
                },
            )
        finally:
            request_id_ctx.reset(req_token)
            user_id_ctx.reset(usr_token)


class SecurityHeadersMiddleware:
    """Attach baseline defensive HTTP security headers on every response via pure ASGI."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers.setdefault("X-Content-Type-Options", "nosniff")
                headers.setdefault("X-Frame-Options", "DENY")
                headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
            await send(message)

        await self.app(scope, receive, send_wrapper)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Initialize core runtime resources on startup and dispose cleanly on shutdown."""
    setup_logging()
    validate_security_config()
    default_rate_limiter.configure_from_settings()
    settings.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    (settings.UPLOAD_DIR / "reports").mkdir(parents=True, exist_ok=True)
    default_model_registry.load_from_settings()
    logger.info(
        "Application startup complete (env=%s, api_prefix=%s)",
        settings.APP_ENV,
        settings.API_V1_STR,
    )
    try:
        yield
    finally:
        default_model_registry.unload()
        await default_rate_limiter.aclose()
        await engine.dispose()
        logger.info("Application shutdown complete; database engine disposed")


def _build_api_v1_router() -> APIRouter:
    api_router = APIRouter(prefix=settings.API_V1_STR)
    api_router.include_router(v1_health_router)
    api_router.include_router(advocacy_router)
    api_router.include_router(aspirations_router)
    api_router.include_router(master_router)
    api_router.include_router(dashboard_router)
    api_router.include_router(reports_router)
    api_router.include_router(workflow_router)
    api_router.include_router(classification_router)
    api_router.include_router(auth_router)
    api_router.include_router(users_router)
    return api_router


def create_app() -> FastAPI:
    """Application factory creating the configured FastAPI instance."""
    application = FastAPI(
        title=settings.PROJECT_NAME,
        description=settings.ORG_NAME,
        version="1.0.0",
        docs_url=settings.DOCS_URL if settings.DEBUG else None,
        redoc_url=settings.REDOCS_URL if settings.DEBUG else None,
        openapi_url=settings.OPENAPI_URL if settings.DEBUG else None,
        lifespan=lifespan,
    )

    register_exception_handlers(application)

    # Registered innermost-to-outermost: CORS executes first on incoming requests
    application.add_middleware(RateLimitMiddleware)
    application.add_middleware(MaintenanceModeMiddleware)
    application.add_middleware(SecurityHeadersMiddleware)
    application.add_middleware(RequestContextLoggingMiddleware)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ORIGINS,
        allow_credentials=("*" not in settings.CORS_ORIGINS),
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["*"],
        expose_headers=[
            "X-Request-ID",
            "X-RateLimit-Limit",
            "X-RateLimit-Remaining",
            "X-RateLimit-Reset",
            "Retry-After",
        ],
    )

    application.include_router(root_health_router)
    application.include_router(_build_api_v1_router())
    return application


app: FastAPI = create_app()
