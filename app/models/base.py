import enum
from datetime import datetime
from typing import Any, Dict, Optional

import sqlalchemy as sa
from sqlalchemy import DateTime, Engine, event, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

MYSQL_TABLE_OPTS: Dict[str, str] = {
    "mysql_engine": "InnoDB",
    "mysql_charset": "utf8mb4",
    "mysql_collate": "utf8mb4_unicode_ci",
}


def mysql_enum(enum_cls: type[enum.Enum], **kwargs: Any) -> sa.Enum:
    """Create a SQLAlchemy Enum column bound to Python Enum `.value` strings."""
    return sa.Enum(
        enum_cls,
        values_callable=lambda obj: [member.value for member in obj],
        **kwargs,
    )


def register_mysql_utc_listener(sync_engine: Engine) -> None:
    """Enforce UTC (+00:00) session timezone on every new MySQL DBAPI connection."""

    @event.listens_for(sync_engine, "connect")
    def _set_mysql_utc_timezone(dbapi_connection: Any, _connection_record: Any) -> None:
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("SET time_zone = '+00:00'")
        finally:
            cursor.close()


class Base(DeclarativeBase):
    """Base declarative class for all SQLAlchemy 2.x ORM models."""

    def to_dict(self) -> Dict[str, Any]:
        """Convert model attributes to a standard python dictionary."""
        return {
            column.name: getattr(self, column.name)
            for column in self.__table__.columns
        }

    def __repr__(self) -> str:
        """Informative string representation for logging and debugging."""
        sensitive_suffixes = (
            "password",
            "kata_sandi",
            "_hash",
            "kode_akses",
            "email_pelapor",
            "whatsapp_pelapor",
            "nomor_whatsapp",
        )
        attrs = ", ".join(
            f"{c.name}={getattr(self, c.name)!r}"
            for c in self.__table__.columns
            if not c.name.lower().endswith(sensitive_suffixes)
        )
        return f"<{self.__class__.__name__}({attrs})>"


class TimestampMixin:
    """Mixin for models requiring created_at and updated_at UTC audit timestamps."""

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class SoftDeleteMixin:
    """Mixin for models supporting non-destructive soft delete via deleted_at."""

    deleted_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        default=None,
    )
