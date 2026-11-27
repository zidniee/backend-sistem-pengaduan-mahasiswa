from fastapi import APIRouter, Depends, Request, Response, status

from app.core.config import settings
from app.core.rate_limiter import rate_limit
from app.models.dependencies import DatabaseSession
from app.modules.auth.schemas import LoginRequest, LoginResponse
from app.modules.auth.service import AuthService

SESSION_COOKIE_NAME = "dpm_ums_session"

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.post(
    "/login",
    response_model=LoginResponse,
    status_code=status.HTTP_200_OK,
    summary="Login pengguna dan terbitkan JWT access token",
    dependencies=[Depends(rate_limit(lambda: settings.RATE_LIMIT_LOGIN, "auth_login"))],
)
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: DatabaseSession,
) -> LoginResponse:
    """Authenticate NIM/Email + password and return JWT token + HttpOnly cookie."""
    login_result = await AuthService.authenticate_login(db, payload)
    is_secure_cookie = (
        request.url.scheme == "https"
        or settings.APP_ENV.strip().lower() == "production"
    )
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=login_result.access_token,
        httponly=True,
        samesite="lax",
        secure=is_secure_cookie,
        path="/",
        max_age=login_result.expires_in if payload.remember_me else None,
    )
    return login_result
