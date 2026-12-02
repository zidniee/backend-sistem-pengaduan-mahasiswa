import asyncio

import pytest
from sqlalchemy import delete, func, select, text

from app.core.config import settings
from app.core.security import hash_password, verify_password
from app.models import (
    Fakultas,
    Kategori,
    LokasiKejadian,
    Pengguna,
    PeranPengguna,
    Permission,
    ProfilPengurus,
    ProgramStudi,
    Role,
    RolePermission,
)
from app.models.seed import (
    DEFAULT_CATEGORIES,
    SeedConfigurationError,
    SeedEnvironmentError,
    ensure_seed_allowed,
    run_initial_seed,
)
from app.modules.rbac import (
    DEFAULT_ROLE_PERMISSION_MATRIX,
    PERMISSION_DEFINITIONS,
    ROLE_DEFINITIONS,
    PermissionCode,
)
from db_guard import TestDatabaseContext


def test_seeding_blocked_in_production_and_staging(monkeypatch: pytest.MonkeyPatch) -> None:
    """Seeding must fail fast outside development/testing environments."""
    for blocked_env in ("production", "PRODUCTION", "staging", ""):
        monkeypatch.setattr(settings, "APP_ENV", blocked_env)
        with pytest.raises(SeedEnvironmentError):
            ensure_seed_allowed()
        with pytest.raises(SeedEnvironmentError):
            asyncio.run(run_initial_seed())


def test_seeding_requires_non_empty_strong_env_passwords(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Seeder must refuse missing or short passwords from environment configuration."""
    monkeypatch.setattr(settings, "APP_ENV", "testing")
    monkeypatch.setattr(settings, "SEED_COORDINATOR_PASSWORD", "")
    with pytest.raises(SeedConfigurationError):
        asyncio.run(run_initial_seed())

    monkeypatch.setattr(settings, "SEED_COORDINATOR_PASSWORD", "12345")
    with pytest.raises(SeedConfigurationError):
        asyncio.run(run_initial_seed())


def test_initial_seed_argon2id_categories_idempotency_and_preservation(
    monkeypatch: pytest.MonkeyPatch,
    unseeded_test_db: TestDatabaseContext,
) -> None:
    """Verify full seeding, Argon2id verification, idempotency, and existing-row safety on isolated test DB."""
    monkeypatch.setattr(settings, "APP_ENV", "testing")
    session_factory = unseeded_test_db.session_factory

    async def _verify_live_seeding() -> None:
        # 0. Confirm isolated test database (never dev DB)
        active_db = await unseeded_test_db.verify_active_connection()
        assert active_db == unseeded_test_db.db_name
        assert active_db != "db_pengaduan_aspirasi"

        # 1. First seed run from empty migrated isolated test DB
        first_result = await run_initial_seed()
        assert first_result.categories_created == len(DEFAULT_CATEGORIES)
        assert first_result.users_created == 3
        assert first_result.profiles_created == 2
        expected_emails = {
            settings.SEED_COORDINATOR_EMAIL.strip().lower(),
            settings.SEED_MEMBER_EMAIL.strip().lower(),
            settings.SEED_STUDENT_EMAIL.strip().lower(),
        }
        expected_category_names = {c.nama for c in DEFAULT_CATEGORIES}

        async with session_factory() as session:
            assert (await session.execute(text("SELECT DATABASE()"))).scalar_one() == unseeded_test_db.db_name
            cat_rows = (
                await session.execute(
                    select(Kategori).where(Kategori.nama.in_(expected_category_names))
                )
            ).scalars().all()
            assert {c.nama for c in cat_rows} == expected_category_names
            assert all(c.is_active for c in cat_rows)
            assert all(c.target_sla_hari >= 2 for c in cat_rows)

            user_rows = (
                await session.execute(select(Pengguna).where(Pengguna.email.in_(expected_emails)))
            ).scalars().all()
            users_by_email = {u.email: u for u in user_rows}
            assert set(users_by_email.keys()) == expected_emails

            coord = users_by_email[settings.SEED_COORDINATOR_EMAIL.strip().lower()]
            member = users_by_email[settings.SEED_MEMBER_EMAIL.strip().lower()]
            student = users_by_email[settings.SEED_STUDENT_EMAIL.strip().lower()]

            assert coord.peran == PeranPengguna.KOORDINATOR
            assert member.peran == PeranPengguna.ANGGOTA
            assert student.peran == PeranPengguna.MAHASISWA

            # Passwords must be Argon2id hashed and verifiable via security.py
            assert coord.kata_sandi.startswith("$argon2id$")
            assert member.kata_sandi.startswith("$argon2id$")
            assert student.kata_sandi.startswith("$argon2id$")
            assert coord.kata_sandi != settings.SEED_COORDINATOR_PASSWORD
            assert verify_password(settings.SEED_COORDINATOR_PASSWORD, coord.kata_sandi)
            assert verify_password(settings.SEED_MEMBER_PASSWORD, member.kata_sandi)
            assert verify_password(settings.SEED_STUDENT_PASSWORD, student.kata_sandi)

            # Profiles exist strictly for koordinator & anggota (1:1), not mahasiswa
            profile_rows = (
                await session.execute(
                    select(ProfilPengurus).where(
                        ProfilPengurus.pengguna_id.in_([coord.id, member.id, student.id])
                    )
                )
            ).scalars().all()
            profile_user_ids = {p.pengguna_id for p in profile_rows}
            assert profile_user_ids == {coord.id, member.id}
            assert student.id not in profile_user_ids

            # RBAC roles, permissions & default role-permissions seeded cleanly:
            # user.manage is granted exclusively to super_admin (0 grants for koordinator/anggota/mahasiswa)
            rbac_roles = (await session.execute(select(Role))).scalars().all()
            rbac_perms = (await session.execute(select(Permission))).scalars().all()
            rbac_links = (await session.execute(select(RolePermission))).scalars().all()
            assert {r.kode for r in rbac_roles} == {r.kode for r in ROLE_DEFINITIONS}
            assert {p.kode for p in rbac_perms} == {p.kode for p in PERMISSION_DEFINITIONS}
            expected_link_count = sum(len(v) for v in DEFAULT_ROLE_PERMISSION_MATRIX.values())
            assert len(rbac_links) == expected_link_count

            role_id_to_kode = {r.id: r.kode for r in rbac_roles}
            user_manage_perm = next(p for p in rbac_perms if p.kode == PermissionCode.USER_MANAGE.value)
            user_manage_holders = {
                role_id_to_kode[link.role_id]
                for link in rbac_links
                if link.permission_id == user_manage_perm.id
            }
            assert user_manage_holders == {PeranPengguna.SUPER_ADMIN.value}

            # Operational master tables stay empty after initial seed (no fabricated UMS data)
            assert (await session.execute(select(func.count(Fakultas.id)))).scalar_one() == 0
            assert (await session.execute(select(func.count(ProgramStudi.id)))).scalar_one() == 0
            assert (await session.execute(select(func.count(LokasiKejadian.id)))).scalar_one() == 0

        # 2. Second run must be completely idempotent (zero creates, zero hash changes)
        second_result = await run_initial_seed()
        assert second_result.categories_created == 0
        assert second_result.categories_skipped == len(DEFAULT_CATEGORIES)
        assert second_result.users_created == 0
        assert second_result.users_skipped == 3
        assert second_result.profiles_created == 0
        assert second_result.profiles_skipped == 2
        assert second_result.roles_created == 0
        assert second_result.roles_skipped == len(ROLE_DEFINITIONS)
        assert second_result.permissions_created == 0
        assert second_result.permissions_skipped == len(PERMISSION_DEFINITIONS)
        assert second_result.role_permissions_created == 0
        assert second_result.role_permissions_skipped == expected_link_count

        async with session_factory() as session:
            coord_after = (
                await session.execute(
                    select(Pengguna).where(
                        Pengguna.email == settings.SEED_COORDINATOR_EMAIL.strip().lower()
                    )
                )
            ).scalar_one()
            assert coord_after.kata_sandi == coord.kata_sandi

        # 3. Existing non-seed rows & customized passwords must NOT be overwritten/deleted
        custom_email = "existing.nonseed@ums.ac.id"
        custom_category = "Kategori Non-Seed Existing"
        custom_student_hash = hash_password("CustomStudentExisting!99")
        original_student_hash = student.kata_sandi

        async with session_factory() as session:
            async with session.begin():
                session.add(
                    Kategori(
                        nama=custom_category,
                        deskripsi="Data uji non-seed yang harus tetap aman.",
                        target_sla_hari=4,
                    )
                )
                session.add(
                    Pengguna(
                        nama="Pengguna Existing Non-Seed",
                        email=custom_email,
                        kata_sandi=hash_password("NonSeedUser!2026"),
                        peran=PeranPengguna.MAHASISWA,
                        nomor_induk="L200239999",
                    )
                )
                db_student = (
                    await session.execute(select(Pengguna).where(Pengguna.id == student.id))
                ).scalar_one()
                db_student.kata_sandi = custom_student_hash

        try:
            third_result = await run_initial_seed()
            assert third_result.users_created == 0
            assert third_result.categories_created == 0

            async with session_factory() as session:
                preserved_cat = (
                    await session.execute(
                        select(Kategori).where(Kategori.nama == custom_category)
                    )
                ).scalar_one_or_none()
                preserved_user = (
                    await session.execute(
                        select(Pengguna).where(Pengguna.email == custom_email)
                    )
                ).scalar_one_or_none()
                student_rechecked = (
                    await session.execute(select(Pengguna).where(Pengguna.id == student.id))
                ).scalar_one()

                assert preserved_cat is not None
                assert preserved_user is not None
                assert student_rechecked.kata_sandi == custom_student_hash
                assert verify_password("CustomStudentExisting!99", student_rechecked.kata_sandi)

                total_categories = (
                    await session.execute(select(func.count(Kategori.id)))
                ).scalar_one()
                assert total_categories >= len(DEFAULT_CATEGORIES) + 1
        finally:
            # Restore clean isolated test DB state after temporary preservation check
            async with session_factory() as session:
                async with session.begin():
                    await session.execute(delete(Pengguna).where(Pengguna.email == custom_email))
                    await session.execute(delete(Kategori).where(Kategori.nama == custom_category))
                    db_student = (
                        await session.execute(select(Pengguna).where(Pengguna.id == student.id))
                    ).scalar_one()
                    db_student.kata_sandi = original_student_hash

        assert first_result.categories_created + first_result.categories_skipped == len(
            DEFAULT_CATEGORIES
        )
        assert first_result.users_created + first_result.users_skipped == 3

    asyncio.run(_verify_live_seeding())
