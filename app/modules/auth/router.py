from fastapi import APIRouter, Depends, Request, Response, status

from app.core.config import settings
from app.core.rate_limiter import extract_client_ip, rate_limit
from app.models.dependencies import DatabaseSession
from app.modules.auth.cookies import (
    clear_auth_cookies,
    set_auth_cookies,
    validate_csrf_for_state_change,
)
from app.modules.auth.dependencies import CurrentUser
from app.modules.auth.schemas import (
    CurrentUserResponse,
    LoginRequest,
    LoginResponse,
    LogoutResponse,
)
from app.modules.auth.service import AuthService

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.post(
    "/login",
    response_model=LoginResponse,
    status_code=status.HTTP_200_OK,
    summary="Login pengguna dengan HttpOnly Cookie",
    dependencies=[Depends(rate_limit(lambda: settings.RATE_LIMIT_LOGIN, "auth_login"))],
)
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: DatabaseSession,
) -> LoginResponse:
    """Authenticate credentials and issue access/refresh/CSRF tokens via cookies only."""
    issued = await AuthService.authenticate_login(
        db,
        payload,
        client_ip=extract_client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )
    set_auth_cookies(
        response,
        request,
        access_token=issued.access_token,
        refresh_token=issued.refresh_token,
        csrf_token=issued.csrf_token,
        access_max_age=issued.access_max_age,
        refresh_max_age=issued.refresh_max_age,
    )
    return issued.response


@router.get(
    "/me",
    response_model=CurrentUserResponse,
    status_code=status.HTTP_200_OK,
    summary="Ambil identitas pengguna aktif dari HttpOnly Cookie",
)
async def get_current_user(
    current_user: CurrentUser,
) -> CurrentUserResponse:
    """Read verified active DB user from authentication dependency and return profile."""
    return CurrentUserResponse(user=AuthService.serialize_user(current_user))


@router.post(
    "/logout",
    response_model=LogoutResponse,
    status_code=status.HTTP_200_OK,
    summary="Akhiri sesi pengguna, cabut refresh token, dan hapus Cookie",
)
async def logout(
    request: Request,
    response: Response,
    db: DatabaseSession,
) -> LogoutResponse:
    """Validate CSRF, revoke active session/refresh token in DB, and clear auth cookies."""
    validate_csrf_for_state_change(request)
    raw_access_token = request.cookies.get(settings.ACCESS_COOKIE_NAME)
    raw_refresh_token = request.cookies.get(settings.REFRESH_COOKIE_NAME)
    result = await AuthService.logout_session(
        db,
        raw_access_token=raw_access_token,
        raw_refresh_token=raw_refresh_token,
    )
    clear_auth_cookies(response, request)
    return result
