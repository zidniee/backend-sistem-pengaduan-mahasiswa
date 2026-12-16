"""Idempotent production bootstrap for canonical ML categories, target units, RBAC, and initial admin account."""

import asyncio
from dataclasses import asdict, dataclass
import json
import os
import re
import sys
from typing import Optional

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger, setup_logging
from app.core.security import _contains_template_placeholder, hash_password
from app.models.registry import register_all_models

register_all_models()

import app.models.session as db_session
from app.models.seed import (
    CategorySeedSpec,
    DEFAULT_CATEGORIES,
    seed_categories,
    seed_rbac_policies,
    seed_target_units,
)
from app.modules.users.models import Pengguna, PeranPengguna

logger = get_logger(__name__)

MIN_BOOTSTRAP_ADMIN_PASSWORD_LENGTH = 12
_EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_ALLOWED_BOOTSTRAP_ROLES: dict[str, PeranPengguna] = {
    "super_admin": PeranPengguna.SUPER_ADMIN,
    "koordinator": PeranPengguna.KOORDINATOR,
}


class ProductionBootstrapError(ValueError):
    """Raised when optional initial production admin bootstrap configuration is invalid."""


@dataclass(frozen=True)
class BootstrapAdminSpec:
    """Validated initial production administrator specification hydrated from env."""

    nama: str
    email: str
    nomor_induk: str
    password: str
    peran: PeranPengguna


@dataclass(frozen=True)
class ProductionBootstrapResult:
    """Summary counts from running idempotent production bootstrap."""

    roles_created: int
    roles_skipped: int
    permissions_created: int
    permissions_skipped: int
    role_permissions_created: int
    role_permissions_skipped: int
    categories_created: int
    categories_skipped: int
    target_units_created: int
    target_units_skipped: int
    admin_created: int
    admin_skipped: int


def _validate_admin_password(password: str) -> None:
    if len(password) < MIN_BOOTSTRAP_ADMIN_PASSWORD_LENGTH:
        raise ProductionBootstrapError(
            f"BOOTSTRAP_ADMIN_PASSWORD minimal {MIN_BOOTSTRAP_ADMIN_PASSWORD_LENGTH} karakter."
        )
    if _contains_template_placeholder(password):
        raise ProductionBootstrapError(
            "BOOTSTRAP_ADMIN_PASSWORD tidak boleh menggunakan nilai placeholder template."
        )
    has_upper = any(ch.isupper() for ch in password)
    has_lower = any(ch.islower() for ch in password)
    has_digit = any(ch.isdigit() for ch in password)
    if not (has_upper and has_lower and has_digit):
        raise ProductionBootstrapError(
            "BOOTSTRAP_ADMIN_PASSWORD wajib mengandung huruf besar, huruf kecil, dan angka."
        )


def build_bootstrap_admin_spec_from_env() -> Optional[BootstrapAdminSpec]:
    """Build optional initial production admin spec from BOOTSTRAP_ADMIN_* environment variables."""
    email = (os.getenv("BOOTSTRAP_ADMIN_EMAIL") or "").strip().lower()
    password = os.getenv("BOOTSTRAP_ADMIN_PASSWORD") or ""
    nama = (os.getenv("BOOTSTRAP_ADMIN_NAME") or "").strip()
    nomor_induk = (os.getenv("BOOTSTRAP_ADMIN_NIM") or "").strip().upper()
    role_raw = (os.getenv("BOOTSTRAP_ADMIN_ROLE") or "super_admin").strip().lower()

    if not email and not password.strip():
        return None

    if not email or not password.strip():
        raise ProductionBootstrapError(
            "BOOTSTRAP_ADMIN_EMAIL dan BOOTSTRAP_ADMIN_PASSWORD wajib diisi bersama."
        )
    if not _EMAIL_PATTERN.match(email):
        raise ProductionBootstrapError("Format BOOTSTRAP_ADMIN_EMAIL tidak valid.")
    if not nama or len(nama) < 2:
        raise ProductionBootstrapError(
            "BOOTSTRAP_ADMIN_NAME wajib diisi minimal 2 karakter saat membuat akun awal."
        )
    if not nomor_induk or len(nomor_induk) < 3:
        raise ProductionBootstrapError(
            "BOOTSTRAP_ADMIN_NIM wajib diisi minimal 3 karakter saat membuat akun awal."
        )
    if role_raw not in _ALLOWED_BOOTSTRAP_ROLES:
        raise ProductionBootstrapError(
            "BOOTSTRAP_ADMIN_ROLE hanya boleh bernilai 'super_admin' atau 'koordinator'."
        )

    _validate_admin_password(password)

    return BootstrapAdminSpec(
        nama=nama,
        email=email,
        nomor_induk=nomor_induk,
        password=password,
        peran=_ALLOWED_BOOTSTRAP_ROLES[role_raw],
    )


async def ensure_initial_admin(
    session: AsyncSession,
    spec: Optional[BootstrapAdminSpec],
) -> tuple[int, int]:
    """Idempotently create the initial production administrator without overwriting existing users."""
    if spec is None:
        return 0, 0

    existing = (
        await session.execute(
            select(Pengguna).where(
                or_(
                    func.lower(Pengguna.email) == spec.email,
                    func.upper(Pengguna.nomor_induk) == spec.nomor_induk,
                )
            )
        )
    ).scalar_one_or_none()

    if existing is not None:
        return 0, 1

    session.add(
        Pengguna(
            nama=spec.nama,
            email=spec.email,
            kata_sandi=hash_password(spec.password),
            peran=spec.peran,
            nomor_induk=spec.nomor_induk,
            status_aktif=True,
        )
    )
    return 1, 0


async def _execute_bootstrap(
    session: AsyncSession,
    *,
    admin_spec: Optional[BootstrapAdminSpec],
    categories: tuple[CategorySeedSpec, ...],
) -> ProductionBootstrapResult:
    (
        roles_created,
        roles_skipped,
        perms_created,
        perms_skipped,
        rp_created,
        rp_skipped,
    ) = await seed_rbac_policies(session)
    cat_created, cat_skipped = await seed_categories(session, categories=categories)
    unit_created, unit_skipped = await seed_target_units(session)
    admin_created, admin_skipped = await ensure_initial_admin(session, admin_spec)

    return ProductionBootstrapResult(
        roles_created=roles_created,
        roles_skipped=roles_skipped,
        permissions_created=perms_created,
        permissions_skipped=perms_skipped,
        role_permissions_created=rp_created,
        role_permissions_skipped=rp_skipped,
        categories_created=cat_created,
        categories_skipped=cat_skipped,
        target_units_created=unit_created,
        target_units_skipped=unit_skipped,
        admin_created=admin_created,
        admin_skipped=admin_skipped,
    )


async def run_production_bootstrap(
    session: Optional[AsyncSession] = None,
    *,
    admin_spec: Optional[BootstrapAdminSpec] = None,
    read_admin_from_env: bool = True,
) -> ProductionBootstrapResult:
    """Run idempotent production reference-data and optional initial admin bootstrap in one ACID transaction."""
    register_all_models()
    resolved_admin = (
        admin_spec
        if admin_spec is not None
        else (build_bootstrap_admin_spec_from_env() if read_admin_from_env else None)
    )

    if session is not None:
        result = await _execute_bootstrap(
            session,
            admin_spec=resolved_admin,
            categories=DEFAULT_CATEGORIES,
        )
        await session.flush()
    else:
        async with db_session.AsyncSessionLocal() as own_session:
            async with own_session.begin():
                result = await _execute_bootstrap(
                    own_session,
                    admin_spec=resolved_admin,
                    categories=DEFAULT_CATEGORIES,
                )

    logger.info(
        "Production bootstrap completed (categories_created=%d, target_units_created=%d, "
        "roles_created=%d, admin_created=%d, admin_skipped=%d)",
        result.categories_created,
        result.target_units_created,
        result.roles_created,
        result.admin_created,
        result.admin_skipped,
    )
    return result


async def _cli_async_main() -> ProductionBootstrapResult:
    try:
        return await run_production_bootstrap()
    finally:
        await db_session.engine.dispose()


def main() -> int:
    """CLI entrypoint for safe production bootstrap."""
    setup_logging()
    try:
        result = asyncio.run(_cli_async_main())
    except ProductionBootstrapError as exc:
        logger.error("Production bootstrap aborted: %s", str(exc))
        print(f"[BOOTSTRAP ABORTED] {exc}", file=sys.stderr)
        return 1

    print(json.dumps(asdict(result), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
