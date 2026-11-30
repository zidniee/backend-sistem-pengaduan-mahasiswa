from typing import Annotated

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


CurrentUser = Annotated[Pengguna, Depends(get_current_user)]
