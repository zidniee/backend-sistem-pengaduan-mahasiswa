import asyncio
from dataclasses import asdict, dataclass
import json
import sys
from typing import List, Optional, Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.core.logging import get_logger, setup_logging
from app.core.security import hash_password
from app.models.registry import register_all_models
import app.models.session as db_session
from app.modules.aspirations.models import Kategori
from app.modules.classification.ml.constants import (
    CANONICAL_CATEGORIES,
    CANONICAL_TARGET_UNIT_SPECS,
)
from app.modules.master.models import UnitTujuan
from app.modules.rbac.models import Permission, Role, RolePermission
from app.modules.rbac.policies import (
    DEFAULT_ROLE_PERMISSION_MATRIX,
    PERMISSION_DEFINITIONS,
    ROLE_DEFINITIONS,
)
from app.modules.users.models import (
    KetersediaanPengurus,
    Pengguna,
    PeranPengguna,
    ProfilPengurus,
)

logger = get_logger(__name__)

ALLOWED_SEED_ENVIRONMENTS = frozenset({"development", "test", "testing"})
MIN_SEED_PASSWORD_LENGTH = 8


class SeedEnvironmentError(RuntimeError):
    """Raised when seeding is attempted outside development/testing environments."""


class SeedConfigurationError(ValueError):
    """Raised when required environment seed credentials are missing or too weak."""


@dataclass(frozen=True)
class CategorySeedSpec:
    """Canonical master aspiration category specification."""

    nama: str
    deskripsi: str
    target_sla_hari: int
    is_active: bool = True


@dataclass(frozen=True)
class StaffProfileSeedSpec:
    """Operational Commission I profile specification for staff test accounts."""

    komisi: str
    jabatan: str
    fakultas: str
    prodi: str
    spesialisasi: List[str]
    ketersediaan: KetersediaanPengurus
    kapasitas_maksimal: int


@dataclass(frozen=True)
class TestUserSeedSpec:
    """Test user specification hydrated strictly from environment settings."""

    nama: str
    email: str
    nomor_induk: str
    password: str
    peran: PeranPengguna
    profile: Optional[StaffProfileSeedSpec] = None


@dataclass(frozen=True)
class SeedResult:
    """Summary counts from running initial data seeding."""

    categories_created: int
    categories_skipped: int
    users_created: int
    users_skipped: int
    profiles_created: int
    profiles_skipped: int
    roles_created: int = 0
    roles_skipped: int = 0
    permissions_created: int = 0
    permissions_skipped: int = 0
    role_permissions_created: int = 0
    role_permissions_skipped: int = 0
    target_units_created: int = 0
    target_units_skipped: int = 0


# Canonical 9 categories aligned with final Linear SVM + TF-IDF dataset & artifact
DEFAULT_CATEGORIES: tuple[CategorySeedSpec, ...] = tuple(
    CategorySeedSpec(nama=nama, deskripsi=deskripsi, target_sla_hari=sla)
    for nama, deskripsi, sla in CANONICAL_CATEGORIES
)

LEGACY_SEED_CATEGORY_NAMES: tuple[str, ...] = (
    "Fasilitas Kampus",
    "Finansial & UKT",
    "Akademik & KRS",
    "Keamanan Kampus",
    "Kebijakan Ormawa",
    "Layanan Daring & SIA",
)


def ensure_seed_allowed() -> str:
    """Block seeding outside explicitly permitted development/test environments."""
    env_name = (settings.APP_ENV or "").strip().lower()
    if env_name not in ALLOWED_SEED_ENVIRONMENTS:
        raise SeedEnvironmentError(
            f"Seeding diblokir pada lingkungan {settings.APP_ENV!r}. "
            "Hanya diizinkan pada development atau testing."
        )
    return env_name


def _require_env_credential(value: Optional[str], var_name: str, *, is_password: bool = False) -> str:
    cleaned = value.strip() if isinstance(value, str) else ""
    if not cleaned:
        raise SeedConfigurationError(
            f"Variabel environment {var_name} wajib diisi sebelum menjalankan seeding."
        )
    if is_password and len(cleaned) < MIN_SEED_PASSWORD_LENGTH:
        raise SeedConfigurationError(
            f"Variabel environment {var_name} minimal harus {MIN_SEED_PASSWORD_LENGTH} karakter."
        )
    return cleaned


def build_test_user_specs() -> tuple[TestUserSeedSpec, ...]:
    """Build test user specifications strictly from environment variables."""
    coord_email = _require_env_credential(settings.SEED_COORDINATOR_EMAIL, "SEED_COORDINATOR_EMAIL").lower()
    coord_password = _require_env_credential(
        settings.SEED_COORDINATOR_PASSWORD,
        "SEED_COORDINATOR_PASSWORD",
        is_password=True,
    )

    member_email = _require_env_credential(settings.SEED_MEMBER_EMAIL, "SEED_MEMBER_EMAIL").lower()
    member_password = _require_env_credential(
        settings.SEED_MEMBER_PASSWORD,
        "SEED_MEMBER_PASSWORD",
        is_password=True,
    )

    student_email = _require_env_credential(settings.SEED_STUDENT_EMAIL, "SEED_STUDENT_EMAIL").lower()
    student_password = _require_env_credential(
        settings.SEED_STUDENT_PASSWORD,
        "SEED_STUDENT_PASSWORD",
        is_password=True,
    )

    emails = {coord_email, member_email, student_email}
    if len(emails) != 3:
        raise SeedConfigurationError(
            "Email akun pengujian koordinator, anggota, dan mahasiswa harus saling unik."
        )

    return (
        TestUserSeedSpec(
            nama=settings.SEED_COORDINATOR_NAME.strip() or "Muhammad Rafli Pratama",
            email=coord_email,
            nomor_induk=settings.SEED_COORDINATOR_NIM.strip() or "C100230042",
            password=coord_password,
            peran=PeranPengguna.KOORDINATOR,
            profile=StaffProfileSeedSpec(
                komisi="Komisi I (Advokasi & Pengawasan)",
                jabatan="Ketua Komisi I — Advokasi & Pengawasan",
                fakultas="Fakultas Hukum",
                prodi="Ilmu Hukum",
                spesialisasi=[
                    "Fasilitas & Infrastruktur Kampus",
                    "Kemahasiswaan, Beasiswa, & Talenta",
                    "Kekerasan, Perundungan, & Diskriminasi",
                ],
                ketersediaan=KetersediaanPengurus.TERSEDIA,
                kapasitas_maksimal=10,
            ),
        ),
        TestUserSeedSpec(
            nama=settings.SEED_MEMBER_NAME.strip() or "Nadia Rahmawati",
            email=member_email,
            nomor_induk=settings.SEED_MEMBER_NIM.strip() or "A510230089",
            password=member_password,
            peran=PeranPengguna.ANGGOTA,
            profile=StaffProfileSeedSpec(
                komisi="Komisi I (Advokasi & Pengawasan)",
                jabatan="Sekretaris Komisi I — Bidang Fasilitas & Sarpras",
                fakultas="FKIP UMS",
                prodi="Pendidikan Guru Sekolah Dasar",
                spesialisasi=[
                    "Fasilitas & Infrastruktur Kampus",
                    "Kekerasan, Perundungan, & Diskriminasi",
                ],
                ketersediaan=KetersediaanPengurus.TERSEDIA,
                kapasitas_maksimal=8,
            ),
        ),
        TestUserSeedSpec(
            nama=settings.SEED_STUDENT_NAME.strip() or "Dimas Pratama",
            email=student_email,
            nomor_induk=settings.SEED_STUDENT_NIM.strip() or "L200230118",
            password=student_password,
            peran=PeranPengguna.MAHASISWA,
            profile=None,
        ),
    )


async def seed_categories(
    session: AsyncSession,
    categories: Sequence[CategorySeedSpec] = DEFAULT_CATEGORIES,
) -> tuple[int, int]:
    """Idempotently insert master categories and deactivate legacy 6-class seed rows if present."""
    names = [cat.nama for cat in categories]
    existing_rows = await session.execute(
        select(Kategori).where(Kategori.nama.in_([*names, *LEGACY_SEED_CATEGORY_NAMES]))
    )
    existing_by_name = {row.nama: row for row in existing_rows.scalars().all()}

    for legacy_name in LEGACY_SEED_CATEGORY_NAMES:
        legacy_row = existing_by_name.get(legacy_name)
        if legacy_row is not None and legacy_row.is_active:
            legacy_row.is_active = False

    created = 0
    skipped = 0
    for spec in categories:
        existing_row = existing_by_name.get(spec.nama)
        if existing_row is not None:
            if not existing_row.is_active or existing_row.deleted_at is not None:
                existing_row.is_active = spec.is_active
                existing_row.deleted_at = None
            skipped += 1
            continue
        session.add(
            Kategori(
                nama=spec.nama,
                deskripsi=spec.deskripsi,
                target_sla_hari=spec.target_sla_hari,
                is_active=spec.is_active,
            )
        )
        created += 1

    return created, skipped


async def seed_target_units(session: AsyncSession) -> tuple[int, int]:
    """Idempotently ensure the 13 verified canonical ML target units exist in `unit_tujuan`."""
    codes = [kode for kode, _nama in CANONICAL_TARGET_UNIT_SPECS]
    existing_rows = await session.execute(
        select(UnitTujuan).where(UnitTujuan.kode.in_(codes))
    )
    existing_by_kode = {row.kode: row for row in existing_rows.scalars().all()}

    created = 0
    skipped = 0
    for kode, nama in CANONICAL_TARGET_UNIT_SPECS:
        existing_row = existing_by_kode.get(kode)
        if existing_row is not None:
            if existing_row.ml_class_label is None:
                existing_row.ml_class_label = nama
            skipped += 1
            continue
        session.add(
            UnitTujuan(
                kode=kode,
                nama=nama,
                ml_class_label=nama,
                is_active=True,
            )
        )
        created += 1

    return created, skipped


async def seed_test_users(
    session: AsyncSession,
    specs: Sequence[TestUserSeedSpec],
) -> tuple[int, int, int, int]:
    """Idempotently insert test accounts with Argon2id hashes without resetting existing passwords."""
    emails = [spec.email for spec in specs]
    result = await session.execute(
        select(Pengguna)
        .options(selectinload(Pengguna.profil_pengurus))
        .where(Pengguna.email.in_(emails))
    )
    existing_by_email = {user.email.lower(): user for user in result.scalars().all()}

    users_created = 0
    users_skipped = 0
    profiles_created = 0
    profiles_skipped = 0

    for spec in specs:
        existing_user = existing_by_email.get(spec.email)
        if existing_user is None:
            new_user = Pengguna(
                nama=spec.nama,
                email=spec.email,
                kata_sandi=hash_password(spec.password),
                peran=spec.peran,
                nomor_induk=spec.nomor_induk,
                status_aktif=True,
            )
            if spec.profile is not None:
                new_user.profil_pengurus = ProfilPengurus(
                    komisi=spec.profile.komisi,
                    jabatan=spec.profile.jabatan,
                    fakultas=spec.profile.fakultas,
                    prodi=spec.profile.prodi,
                    spesialisasi_json=list(spec.profile.spesialisasi),
                    ketersediaan=spec.profile.ketersediaan,
                    kapasitas_maksimal=spec.profile.kapasitas_maksimal,
                )
                profiles_created += 1
            session.add(new_user)
            users_created += 1
            continue

        # Preserve existing user attributes and password hash unconditionally
        users_skipped += 1
        if spec.profile is not None:
            is_staff_role = existing_user.peran in (
                PeranPengguna.KOORDINATOR,
                PeranPengguna.ANGGOTA,
            )
            if is_staff_role and existing_user.profil_pengurus is None:
                existing_user.profil_pengurus = ProfilPengurus(
                    komisi=spec.profile.komisi,
                    jabatan=spec.profile.jabatan,
                    fakultas=spec.profile.fakultas,
                    prodi=spec.profile.prodi,
                    spesialisasi_json=list(spec.profile.spesialisasi),
                    ketersediaan=spec.profile.ketersediaan,
                    kapasitas_maksimal=spec.profile.kapasitas_maksimal,
                )
                profiles_created += 1
            else:
                profiles_skipped += 1

    return users_created, users_skipped, profiles_created, profiles_skipped


async def seed_rbac_policies(
    session: AsyncSession,
) -> tuple[int, int, int, int, int, int]:
    """Idempotently ensure master RBAC roles, permissions, and default mappings exist."""
    existing_roles = {
        r.kode.lower(): r
        for r in (await session.execute(select(Role))).scalars().all()
    }
    roles_created = 0
    roles_skipped = 0
    for role_def in ROLE_DEFINITIONS:
        if role_def.kode in existing_roles:
            roles_skipped += 1
            continue
        role_row = Role(
            kode=role_def.kode,
            nama=role_def.nama,
            deskripsi=role_def.deskripsi,
            is_active=role_def.is_active,
        )
        session.add(role_row)
        existing_roles[role_def.kode] = role_row
        roles_created += 1

    existing_perms = {
        p.kode.lower(): p
        for p in (await session.execute(select(Permission))).scalars().all()
    }
    perms_created = 0
    perms_skipped = 0
    for perm_def in PERMISSION_DEFINITIONS:
        if perm_def.kode in existing_perms:
            perms_skipped += 1
            continue
        perm_row = Permission(
            kode=perm_def.kode,
            nama=perm_def.nama,
            modul=perm_def.modul,
            deskripsi=perm_def.deskripsi,
            is_active=perm_def.is_active,
        )
        session.add(perm_row)
        existing_perms[perm_def.kode] = perm_row
        perms_created += 1

    await session.flush()

    existing_pairs = {
        (row[0], row[1])
        for row in (
            await session.execute(
                select(RolePermission.role_id, RolePermission.permission_id)
            )
        ).all()
    }
    mappings_created = 0
    mappings_skipped = 0
    for role_kode, perm_codes in DEFAULT_ROLE_PERMISSION_MATRIX.items():
        role_row = existing_roles.get(role_kode)
        if role_row is None:
            continue
        for perm_code in perm_codes:
            perm_row = existing_perms.get(perm_code.value)
            if perm_row is None:
                continue
            pair = (role_row.id, perm_row.id)
            if pair in existing_pairs:
                mappings_skipped += 1
                continue
            session.add(RolePermission(role_id=role_row.id, permission_id=perm_row.id))
            existing_pairs.add(pair)
            mappings_created += 1

    return (
        roles_created,
        roles_skipped,
        perms_created,
        perms_skipped,
        mappings_created,
        mappings_skipped,
    )


async def _execute_seed(
    session: AsyncSession,
    user_specs: Sequence[TestUserSeedSpec],
    categories: Sequence[CategorySeedSpec],
) -> SeedResult:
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
    users_created, users_skipped, profiles_created, profiles_skipped = await seed_test_users(
        session,
        specs=user_specs,
    )
    return SeedResult(
        categories_created=cat_created,
        categories_skipped=cat_skipped,
        users_created=users_created,
        users_skipped=users_skipped,
        profiles_created=profiles_created,
        profiles_skipped=profiles_skipped,
        roles_created=roles_created,
        roles_skipped=roles_skipped,
        permissions_created=perms_created,
        permissions_skipped=perms_skipped,
        role_permissions_created=rp_created,
        role_permissions_skipped=rp_skipped,
        target_units_created=unit_created,
        target_units_skipped=unit_skipped,
    )


async def run_initial_seed(
    session: Optional[AsyncSession] = None,
    *,
    categories: Sequence[CategorySeedSpec] = DEFAULT_CATEGORIES,
) -> SeedResult:
    """Run environment-guarded, idempotent initial data seeding in an ACID transaction."""
    register_all_models()
    env_name = ensure_seed_allowed()
    user_specs = build_test_user_specs()

    if session is not None:
        result = await _execute_seed(session, user_specs=user_specs, categories=categories)
        await session.flush()
    else:
        async with db_session.AsyncSessionLocal() as own_session:
            async with own_session.begin():
                result = await _execute_seed(
                    own_session,
                    user_specs=user_specs,
                    categories=categories,
                )

    logger.info(
        "Initial seeding completed (env=%s, categories_created=%d, categories_skipped=%d, "
        "users_created=%d, users_skipped=%d, profiles_created=%d, profiles_skipped=%d)",
        env_name,
        result.categories_created,
        result.categories_skipped,
        result.users_created,
        result.users_skipped,
        result.profiles_created,
        result.profiles_skipped,
    )
    return result


async def _cli_async_main() -> SeedResult:
    try:
        return await run_initial_seed()
    finally:
        await db_session.engine.dispose()


def main() -> int:
    """CLI entrypoint for running initial data seeding safely."""
    setup_logging()
    try:
        result = asyncio.run(_cli_async_main())
    except (SeedEnvironmentError, SeedConfigurationError) as exc:
        logger.error("Initial seeding aborted: %s", str(exc))
        print(f"[SEED ABORTED] {exc}", file=sys.stderr)
        return 1

    print(json.dumps(asdict(result), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
