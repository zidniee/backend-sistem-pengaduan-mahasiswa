from datetime import datetime, timezone
import hashlib
from typing import Optional, Sequence, Tuple

from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.modules.auth.models import RiwayatRefreshToken, SesiPengguna
from app.modules.users.models import Pengguna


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
            token_generation=1,
            expires_at=expires_at,
            ip_address=ip_address[:45] if ip_address else None,
            user_agent=user_agent[:255] if user_agent else None,
        )
        session.add(record)
        await session.flush()
        session.add(
            RiwayatRefreshToken(
                sesi_id=record.id,
                token_hash=refresh_token_hash,
                generation=1,
            )
        )
        return record

    @staticmethod
    async def get_by_session_id(
        session: AsyncSession,
        session_id: str,
    ) -> Optional[SesiPengguna]:
        stmt = select(SesiPengguna).where(SesiPengguna.session_id == session_id)
        return (await session.execute(stmt)).scalar_one_or_none()

    @staticmethod
    async def get_session_and_user_by_session_id(
        session: AsyncSession,
        session_id: str,
        *,
        with_staff_profile: bool = False,
        with_student_profile: bool = False,
    ) -> Optional[Tuple[SesiPengguna, Pengguna]]:
        """Fetch session and non-deleted Pengguna row in a single JOIN round-trip."""
        stmt = (
            select(SesiPengguna, Pengguna)
            .join(Pengguna, SesiPengguna.pengguna_id == Pengguna.id)
            .where(SesiPengguna.session_id == session_id)
        )
        if with_staff_profile:
            stmt = stmt.options(joinedload(Pengguna.profil_pengurus))
        if with_student_profile:
            stmt = stmt.options(joinedload(Pengguna.profil_mahasiswa))
        row = (await session.execute(stmt)).unique().first()
        if row is None:
            return None
        return row[0], row[1]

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
    async def get_history_and_lock_session_by_token_hash(
        session: AsyncSession,
        token_hash: str,
    ) -> Tuple[Optional[RiwayatRefreshToken], Optional[SesiPengguna]]:
        """Acquire canonical row lock (parent SesiPengguna first, then token history row)."""
        sesi_id = (
            await session.execute(
                select(RiwayatRefreshToken.sesi_id).where(
                    RiwayatRefreshToken.token_hash == token_hash
                )
            )
        ).scalar_one_or_none()

        if sesi_id is None:
            sesi_id = (
                await session.execute(
                    select(SesiPengguna.id).where(
                        SesiPengguna.refresh_token_hash == token_hash
                    )
                )
            ).scalar_one_or_none()

        if sesi_id is None:
            return None, None

        # Always lock parent SesiPengguna first to serialize concurrent /refresh calls & prevent deadlocks
        sesi = (
            await session.execute(
                select(SesiPengguna)
                .where(SesiPengguna.id == sesi_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        if sesi is None:
            return None, None

        current_history = (
            await session.execute(
                select(RiwayatRefreshToken)
                .where(RiwayatRefreshToken.token_hash == token_hash)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()

        return current_history, sesi

    @staticmethod
    async def rotate_refresh_token(
        session: AsyncSession,
        *,
        sesi: SesiPengguna,
        current_history: Optional[RiwayatRefreshToken],
        new_token_hash: str,
        now_utc: datetime,
    ) -> SesiPengguna:
        """Retire current refresh token and append next generation hash atomically."""
        new_generation = (sesi.token_generation or 1) + 1
        if current_history is not None:
            current_history.rotated_at = now_utc

        sesi.refresh_token_hash = new_token_hash
        sesi.token_generation = new_generation
        sesi.last_rotated_at = now_utc

        session.add(
            RiwayatRefreshToken(
                sesi_id=sesi.id,
                token_hash=new_token_hash,
                generation=new_generation,
            )
        )
        return sesi

    @staticmethod
    async def _revoke_sessions_by_ids(
        session: AsyncSession,
        target_ids: Sequence[int],
        *,
        reason: str,
        now_utc: Optional[datetime] = None,
    ) -> int:
        if not target_ids:
            return 0
        revoked_ts = now_utc or datetime.now(timezone.utc)
        res = await session.execute(
            update(SesiPengguna)
            .where(SesiPengguna.id.in_(target_ids), SesiPengguna.revoked_at.is_(None))
            .values(revoked_at=revoked_ts, revoked_reason=reason)
        )
        await session.execute(
            update(RiwayatRefreshToken)
            .where(
                RiwayatRefreshToken.sesi_id.in_(target_ids),
                RiwayatRefreshToken.revoked_at.is_(None),
            )
            .values(revoked_at=revoked_ts)
        )
        return int(res.rowcount or 0)

    @classmethod
    async def revoke_session_family(
        cls,
        session: AsyncSession,
        *,
        sesi_id: int,
        reason: str,
        now_utc: Optional[datetime] = None,
    ) -> int:
        """Revoke one session family and all associated historical refresh tokens."""
        return await cls._revoke_sessions_by_ids(
            session,
            [sesi_id],
            reason=reason,
            now_utc=now_utc,
        )

    @classmethod
    async def revoke_session(
        cls,
        session: AsyncSession,
        *,
        session_id: Optional[str] = None,
        refresh_token_hash: Optional[str] = None,
        reason: str = "USER_LOGOUT",
    ) -> int:
        """Idempotently mark matching active session(s) and their token history as revoked."""
        filters = []
        if session_id:
            filters.append(SesiPengguna.session_id == session_id)
        if refresh_token_hash:
            filters.append(SesiPengguna.refresh_token_hash == refresh_token_hash)

        if not filters:
            return 0

        target_ids = list(
            (
                await session.execute(
                    select(SesiPengguna.id).where(
                        or_(*filters), SesiPengguna.revoked_at.is_(None)
                    )
                )
            )
            .scalars()
            .all()
        )
        return await cls._revoke_sessions_by_ids(session, target_ids, reason=reason)

    @classmethod
    async def revoke_all_for_user(
        cls,
        session: AsyncSession,
        pengguna_id: int,
        *,
        reason: str = "SECURITY_REVOCATION",
    ) -> int:
        """Revoke all active sessions & refresh tokens for a target user in UTC."""
        target_ids = list(
            (
                await session.execute(
                    select(SesiPengguna.id).where(
                        SesiPengguna.pengguna_id == pengguna_id,
                        SesiPengguna.revoked_at.is_(None),
                    )
                )
            )
            .scalars()
            .all()
        )
        return await cls._revoke_sessions_by_ids(session, target_ids, reason=reason)
