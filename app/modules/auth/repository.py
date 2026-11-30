from datetime import datetime, timezone
import hashlib
from typing import Optional

from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.auth.models import SesiPengguna


def hash_refresh_token(raw_token: str) -> str:
    """Compute SHA-256 hex digest of a raw refresh token for safe DB storage."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def ensure_utc_datetime(dt: datetime) -> datetime:
    """Normalize naive MySQL UTC datetimes to timezone-aware UTC datetimes."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class SessionRepository:
    """Data access operations for stateful session & refresh token revocation."""

    @staticmethod
    async def create_session(
        session: AsyncSession,
        *,
        session_id: str,
        pengguna_id: int,
        refresh_token_hash: str,
        remember_me: bool,
        expires_at: datetime,
        ip_address: Optional[str] = None,
        user_agent: Optional[str] = None,
    ) -> SesiPengguna:
        record = SesiPengguna(
            session_id=session_id,
            pengguna_id=pengguna_id,
            refresh_token_hash=refresh_token_hash,
            remember_me=remember_me,
            expires_at=expires_at,
            ip_address=ip_address[:45] if ip_address else None,
            user_agent=user_agent[:255] if user_agent else None,
        )
        session.add(record)
        return record

    @staticmethod
    async def get_by_session_id(
        session: AsyncSession,
        session_id: str,
    ) -> Optional[SesiPengguna]:
        stmt = select(SesiPengguna).where(SesiPengguna.session_id == session_id)
        return (await session.execute(stmt)).scalar_one_or_none()

    @staticmethod
    async def get_by_refresh_token_hash(
        session: AsyncSession,
        refresh_token_hash: str,
    ) -> Optional[SesiPengguna]:
        stmt = select(SesiPengguna).where(
            SesiPengguna.refresh_token_hash == refresh_token_hash
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    @staticmethod
    async def revoke_session(
        session: AsyncSession,
        *,
        session_id: Optional[str] = None,
        refresh_token_hash: Optional[str] = None,
    ) -> int:
        """Idempotently mark matching active session(s) as revoked in UTC."""
        filters = []
        if session_id:
            filters.append(SesiPengguna.session_id == session_id)
        if refresh_token_hash:
            filters.append(SesiPengguna.refresh_token_hash == refresh_token_hash)

        if not filters:
            return 0

        stmt = (
            update(SesiPengguna)
            .where(or_(*filters), SesiPengguna.revoked_at.is_(None))
            .values(revoked_at=datetime.now(timezone.utc))
        )
        result = await session.execute(stmt)
        return int(result.rowcount or 0)
