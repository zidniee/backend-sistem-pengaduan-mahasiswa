from datetime import datetime
from typing import TYPE_CHECKING, Optional

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, String, UniqueConstraint, text
from sqlalchemy.dialects.mysql import INTEGER
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import MYSQL_TABLE_OPTS, Base, TimestampMixin

if TYPE_CHECKING:
    from app.modules.users.models import Pengguna


class SesiPengguna(Base, TimestampMixin):
    """Stateful user session & hashed refresh token store for revocation and logout."""

    __tablename__ = "sesi_pengguna"
    __table_args__ = (
        UniqueConstraint("session_id", name="uq_sesi_session_id"),
        UniqueConstraint("refresh_token_hash", name="uq_sesi_refresh_hash"),
        Index("idx_sesi_pengguna_aktif", "pengguna_id", "revoked_at"),
        Index("idx_sesi_expires", "expires_at"),
        MYSQL_TABLE_OPTS,
    )

    id: Mapped[int] = mapped_column(INTEGER(unsigned=True), primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(String(64), nullable=False)
    pengguna_id: Mapped[int] = mapped_column(
        INTEGER(unsigned=True),
        ForeignKey("pengguna.id", name="fk_sesi_pengguna", ondelete="CASCADE", onupdate="CASCADE"),
        nullable=False,
    )
    refresh_token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    remember_me: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default=text("0"),
        nullable=False,
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        default=None,
    )
    ip_address: Mapped[Optional[str]] = mapped_column(String(45), nullable=True)
    user_agent: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    pengguna: Mapped["Pengguna"] = relationship("Pengguna", back_populates="sesi_list")
