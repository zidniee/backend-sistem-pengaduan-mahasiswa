from fastapi import APIRouter, Depends, Request, Response, status

from app.core.config import settings
from app.core.exceptions import ForbiddenException, UnauthorizedException
from app.core.rate_limiter import (
    clear_login_rate_limits,
    extract_client_ip,
    login_rate_limit,
    rate_limit,
    record_login_failure,
)
from app.core.response import error_response
from app.models.dependencies import DatabaseSession
from app.modules.auth.cookies import (
    clear_auth_cookies,
    set_auth_cookies,
    validate_csrf_for_state_change,
)
from app.modules.auth.dependencies import CurrentUserWithStaffProfile
from app.modules.auth.schemas import (
    CurrentUserResponse,
    LoginRequest,
    LoginResponse,
    LogoutResponse,
    RefreshResponse,
)
from app.modules.auth.service import AuthService, _BaseCookieIssueResult

router = APIRouter(prefix="/auth", tags=["Authentication"])


def _apply_auth_cookies(
    response: Response,
    request: Request,
    issued: _BaseCookieIssueResult,
) -> None:
    """Attach rotated/issued access, refresh, and CSRF cookies to response."""
    set_auth_cookies(
        response,
        request,
        access_token=issued.access_token,
        refresh_token=issued.refresh_token,
        csrf_token=issued.csrf_token,
        access_max_age=issued.access_max_age,
        refresh_max_age=issued.refresh_max_age,
    )


@router.post(
    "/login",
    response_model=LoginResponse,
    status_code=status.HTTP_200_OK,
    summary="Login pengguna dengan HttpOnly Cookie",
    dependencies=[Depends(login_rate_limit())],
)
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: DatabaseSession,
) -> LoginResponse:
    """Authenticate credentials and issue access/refresh/CSRF tokens via cookies only."""
    try:
        issued = await AuthService.authenticate_login(
            db,
            payload,
            client_ip=extract_client_ip(request),
            user_agent=request.headers.get("user-agent"),
        )
    except (UnauthorizedException, ForbiddenException):
        await record_login_failure(request)
        raise

    await clear_login_rate_limits(request)
    _apply_auth_cookies(response, request, issued)
    return issued.response


@router.post(
    "/refresh",
    response_model=RefreshResponse,
    status_code=status.HTTP_200_OK,
    summary="Rotasi refresh token dan perbarui access token HttpOnly Cookie",
    dependencies=[Depends(rate_limit(lambda: settings.RATE_LIMIT, "auth_refresh"))],
)
async def refresh_session(
    request: Request,
    response: Response,
    db: DatabaseSession,
):
    """Validate CSRF & rotate stateful refresh token; revoke family and clear cookies on reuse/failure."""
    validate_csrf_for_state_change(request)
    raw_refresh_token = request.cookies.get(settings.REFRESH_COOKIE_NAME)
    try:
        issued = await AuthService.refresh_access_session(db, raw_refresh_token)
    except (UnauthorizedException, ForbiddenException) as exc:
        err_resp = error_response(
            message=exc.message,
            code=exc.code,
            status_code=exc.status_code,
            details=exc.details,
            headers=exc.headers,
        )
        clear_auth_cookies(err_resp, request)
        return err_resp

    _apply_auth_cookies(response, request, issued)
    return issued.response


@router.get(
    "/me",
    response_model=CurrentUserResponse,
    status_code=status.HTTP_200_OK,
    summary="Ambil identitas pengguna aktif dari HttpOnly Cookie",
)
async def get_current_user(
    current_user: CurrentUserWithStaffProfile,
    db: DatabaseSession,
) -> CurrentUserResponse:
    """Read verified active DB user from authentication dependency and return profile."""
    permissions = await AuthService.resolve_user_permissions(db, current_user)
    return CurrentUserResponse(
        user=AuthService.serialize_user(current_user, permissions=permissions)
    )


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
