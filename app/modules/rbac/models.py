from typing import List, Optional

from sqlalchemy import Boolean, ForeignKey, Index, String, Text, UniqueConstraint, text
from sqlalchemy.dialects.mysql import INTEGER
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import MYSQL_TABLE_OPTS, Base, TimestampMixin


class Role(Base, TimestampMixin):
    """Master RBAC role table bound logically to pengguna.peran via unique `kode`."""

    __tablename__ = "roles"
    __table_args__ = (
        UniqueConstraint("kode", name="uq_roles_kode"),
        MYSQL_TABLE_OPTS,
    )

    id: Mapped[int] = mapped_column(INTEGER(unsigned=True), primary_key=True, autoincrement=True)
    kode: Mapped[str] = mapped_column(String(50), nullable=False)
    nama: Mapped[str] = mapped_column(String(100), nullable=False)
    deskripsi: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default=text("1"),
        nullable=False,
    )

    role_permissions: Mapped[List["RolePermission"]] = relationship(
        "RolePermission",
        back_populates="role",
        cascade="all, delete-orphan",
    )
    permissions: Mapped[List["Permission"]] = relationship(
        "Permission",
        secondary="role_permissions",
        back_populates="roles",
        viewonly=True,
    )


class Permission(Base, TimestampMixin):
    """Canonical fine-grained authorization permissions."""

    __tablename__ = "permissions"
    __table_args__ = (
        UniqueConstraint("kode", name="uq_permissions_kode"),
        Index("idx_permissions_modul", "modul"),
        MYSQL_TABLE_OPTS,
    )

    id: Mapped[int] = mapped_column(INTEGER(unsigned=True), primary_key=True, autoincrement=True)
    kode: Mapped[str] = mapped_column(String(80), nullable=False)
    nama: Mapped[str] = mapped_column(String(120), nullable=False)
    modul: Mapped[str] = mapped_column(String(50), nullable=False)
    deskripsi: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default=text("1"),
        nullable=False,
    )

    role_permissions: Mapped[List["RolePermission"]] = relationship(
        "RolePermission",
        back_populates="permission",
        cascade="all, delete-orphan",
    )
    roles: Mapped[List["Role"]] = relationship(
        "Role",
        secondary="role_permissions",
        back_populates="permissions",
        viewonly=True,
    )


class RolePermission(Base, TimestampMixin):
    """Join table assigning permissions to roles in database."""

    __tablename__ = "role_permissions"
    __table_args__ = (
        UniqueConstraint("role_id", "permission_id", name="uq_role_permission"),
        Index("idx_role_perm_role_id", "role_id"),
        Index("idx_role_perm_permission_id", "permission_id"),
        MYSQL_TABLE_OPTS,
    )

    id: Mapped[int] = mapped_column(INTEGER(unsigned=True), primary_key=True, autoincrement=True)
    role_id: Mapped[int] = mapped_column(
        INTEGER(unsigned=True),
        ForeignKey("roles.id", name="fk_role_perm_role", ondelete="CASCADE", onupdate="CASCADE"),
        nullable=False,
    )
    permission_id: Mapped[int] = mapped_column(
        INTEGER(unsigned=True),
        ForeignKey(
            "permissions.id",
            name="fk_role_perm_permission",
            ondelete="CASCADE",
            onupdate="CASCADE",
        ),
        nullable=False,
    )

    role: Mapped["Role"] = relationship("Role", back_populates="role_permissions")
    permission: Mapped["Permission"] = relationship(
        "Permission",
        back_populates="role_permissions",
    )
