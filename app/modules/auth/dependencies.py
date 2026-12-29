from typing import Annotated, Optional

from fastapi import Depends, Request

from app.core.config import settings
from app.core.logging import user_id_ctx
from app.models.dependencies import DatabaseSession
from app.modules.auth.service import AuthService
from app.modules.users.models import Pengguna


async def get_current_user(
    request: Request,
    db: DatabaseSession,
) -> Pengguna:
    """FastAPI authentication dependency resolving active DB user solely from HttpOnly cookie."""
    raw_access_token = request.cookies.get(settings.ACCESS_COOKIE_NAME)
    user = await AuthService.authenticate_access_session(db, raw_access_token)
    user_id_ctx.set(str(user.id))
    return user


async def get_current_user_with_staff_profile(
    request: Request,
    db: DatabaseSession,
) -> Pengguna:
    """Resolve authenticated DB user with staff profile eagerly joined for `/auth/me`."""
    raw_access_token = request.cookies.get(settings.ACCESS_COOKIE_NAME)
    user = await AuthService.authenticate_access_session(
        db,
        raw_access_token,
        with_staff_profile=True,
    )
    user_id_ctx.set(str(user.id))
    return user


async def get_optional_current_user(
    request: Request,
    db: DatabaseSession,
) -> Optional[Pengguna]:
    """Resolve authenticated DB user when session cookie is present; return None for guests.

    Fail-closed: if the access session cookie is present but invalid/revoked/expired,
    raises 401/403 rather than silently downgrading an authenticated submission to guest.
    """
    raw_access_token = request.cookies.get(settings.ACCESS_COOKIE_NAME)
    if raw_access_token is None or not raw_access_token.strip():
        return None
    user = await AuthService.authenticate_access_session(
        db,
        raw_access_token,
        with_student_profile=True,
    )
    user_id_ctx.set(str(user.id))
    return user


CurrentUser = Annotated[Pengguna, Depends(get_current_user)]
CurrentUserWithStaffProfile = Annotated[Pengguna, Depends(get_current_user_with_staff_profile)]
OptionalCurrentUser = Annotated[Optional[Pengguna], Depends(get_optional_current_user)]
