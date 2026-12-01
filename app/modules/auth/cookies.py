from urllib.parse import urlparse

from fastapi import Request, Response

from app.core.config import settings
from app.core.exceptions import ForbiddenException
from app.core.security import constant_time_compare

_EXPIRED_COOKIE_DATE = "Thu, 01 Jan 1970 00:00:00 GMT"


def _normalize_origin(raw: str) -> str:
    parsed = urlparse(raw.strip())
    if not parsed.scheme or not parsed.netloc:
        return ""
    return f"{parsed.scheme.lower()}://{parsed.netloc.lower()}"


def _allowed_origins(request: Request) -> set[str]:
    origins = {
        _normalize_origin(origin)
        for origin in settings.CORS_ORIGINS
        if origin and origin.strip() != "*"
    }
    request_origin = f"{request.url.scheme.lower()}://{request.url.netloc.lower()}"
    origins.add(request_origin)
    origins.discard("")
    return origins


def set_auth_cookies(
    response: Response,
    request: Request,
    *,
    access_token: str,
    refresh_token: str,
    csrf_token: str,
    access_max_age: int,
    refresh_max_age: int,
) -> None:
    """Attach HttpOnly access/refresh cookies and readable CSRF double-submit cookie."""
    secure, samesite = settings.resolve_cookie_security(
        request_is_https=(request.url.scheme == "https")
    )

    response.set_cookie(
        key=settings.ACCESS_COOKIE_NAME,
        value=access_token,
        max_age=access_max_age,
        path=settings.ACCESS_COOKIE_PATH,
        domain=settings.COOKIE_DOMAIN,
        secure=secure,
        httponly=True,
        samesite=samesite,
    )
    response.set_cookie(
        key=settings.REFRESH_COOKIE_NAME,
        value=refresh_token,
        max_age=refresh_max_age,
        path=settings.REFRESH_COOKIE_PATH,
        domain=settings.COOKIE_DOMAIN,
        secure=secure,
        httponly=True,
        samesite=samesite,
    )
    response.set_cookie(
        key=settings.CSRF_COOKIE_NAME,
        value=csrf_token,
        max_age=refresh_max_age,
        path=settings.CSRF_COOKIE_PATH,
        domain=settings.COOKIE_DOMAIN,
        secure=secure,
        httponly=False,
        samesite=samesite,
    )


def clear_auth_cookies(response: Response, request: Request) -> None:
    """Clear all authentication cookies using matching Path, Domain, Secure, and SameSite."""
    secure, samesite = settings.resolve_cookie_security(
        request_is_https=(request.url.scheme == "https")
    )
    cookie_specs = (
        (settings.ACCESS_COOKIE_NAME, settings.ACCESS_COOKIE_PATH, True),
        (settings.REFRESH_COOKIE_NAME, settings.REFRESH_COOKIE_PATH, True),
        (settings.CSRF_COOKIE_NAME, settings.CSRF_COOKIE_PATH, False),
    )
    for name, path, httponly in cookie_specs:
        response.set_cookie(
            key=name,
            value="",
            max_age=0,
            expires=_EXPIRED_COOKIE_DATE,
            path=path,
            domain=settings.COOKIE_DOMAIN,
            secure=secure,
            httponly=httponly,
            samesite=samesite,
        )


def validate_csrf_for_state_change(request: Request) -> None:
    """Enforce Origin/Referer origin match and Double-Submit CSRF token verification."""
    allowed = _allowed_origins(request)
    origin_hdr = request.headers.get("origin")
    if origin_hdr is not None:
        if _normalize_origin(origin_hdr) not in allowed:
            raise ForbiddenException(
                message="Permintaan ditolak karena gagal validasi asal permintaan (CSRF).",
                code="CSRF_VALIDATION_FAILED",
            )
    else:
        referer_hdr = request.headers.get("referer")
        if referer_hdr is not None and _normalize_origin(referer_hdr) not in allowed:
            raise ForbiddenException(
                message="Permintaan ditolak karena gagal validasi asal permintaan (CSRF).",
                code="CSRF_VALIDATION_FAILED",
            )

    has_auth_context_cookies = any(
        cookie_name in request.cookies
        for cookie_name in (
            settings.ACCESS_COOKIE_NAME,
            settings.REFRESH_COOKIE_NAME,
            settings.CSRF_COOKIE_NAME,
        )
    )
    if not has_auth_context_cookies:
        return

    csrf_cookie = request.cookies.get(settings.CSRF_COOKIE_NAME) or ""
    csrf_header = request.headers.get(settings.CSRF_HEADER_NAME) or ""
    if not csrf_cookie or not csrf_header or not constant_time_compare(csrf_cookie, csrf_header):
        raise ForbiddenException(
            message="Token CSRF tidak valid atau tidak ditemukan.",
            code="CSRF_VALIDATION_FAILED",
        )


async def require_csrf(request: Request) -> None:
    """FastAPI dependency enforcing Origin/Referer & Double-Submit CSRF verification."""
    validate_csrf_for_state_change(request)
