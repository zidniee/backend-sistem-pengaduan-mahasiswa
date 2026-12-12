"""Phase 2.2.0 Wave 4.1 tests: data model foundation, master tables, RBAC super_admin, and migrations.

All DB operations execute strictly against isolated MySQL `_pytest` databases
validated via `test.db_guard`, never touching development DB `db_pengaduan_aspirasi`.
"""

import asyncio
from datetime import date, datetime, timedelta, timezone
import os
from pathlib import Path
import subprocess
import sys

import pymysql
import pytest
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.core.security import hash_password
from app.models import (
    Aspirasi,
    Fakultas,
    Kategori,
    LokasiKejadian,
    ModeIdentitas,
    Pengguna,
    PeranPengguna,
    Permission,
    ProfilMahasiswa,
    ProgramStudi,
    Role,
    RolePermission,
)
from app.modules.rbac.constants import PermissionCode
from db_guard import (
    TestDatabaseContext,
    resolve_test_database_target,
    validate_test_database_target,
)

BACKEND_ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.usefixtures("seeded_test_db")


def _run_alembic(args: list[str], db_url: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["DATABASE_URL"] = db_url
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=str(BACKEND_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.integration
def test_master_data_tables_empty_unique_and_fk_restrict(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """Master tables start empty, enforce unique constraints (incl. lantai=''), and RESTRICT delete."""

    async def _verify() -> None:
        async with isolated_test_db.session_factory() as session:
            # 1. Zero operational UMS data pre-seeded
            assert (await session.execute(select(func.count(Fakultas.id)))).scalar_one() == 0
            assert (await session.execute(select(func.count(ProgramStudi.id)))).scalar_one() == 0
            assert (await session.execute(select(func.count(LokasiKejadian.id)))).scalar_one() == 0

            # 2. Insert realistic UMS test fixtures inside isolated test DB
            fak = Fakultas(kode="FKI-TEST", nama="Fakultas Komunikasi dan Informatika (Uji)")
            session.add(fak)
            await session.flush()
            fak_id = int(fak.id)

            prodi = ProgramStudi(
                fakultas_id=fak_id,
                kode="IF-S1-TEST",
                nama="Teknik Informatika (Uji)",
                jenjang="S1",
            )
            lok_gedung = LokasiKejadian(nama_gedung="Gedung J (Uji)", lantai="Lantai 2")
            lok_area = LokasiKejadian(nama_gedung="Masjid Kampus (Uji)", lantai="")
            session.add_all([prodi, lok_gedung, lok_area])
            await session.commit()

            # 3. Duplicate (nama_gedung, lantai='') must be blocked by uq_lokasi_gedung_lantai
            session.add(LokasiKejadian(nama_gedung="Masjid Kampus (Uji)", lantai=""))
            with pytest.raises(IntegrityError):
                await session.commit()
            await session.rollback()

            # 4. Duplicate (fakultas_id, nama, jenjang) must be blocked
            session.add(
                ProgramStudi(
                    fakultas_id=fak_id,
                    nama="Teknik Informatika (Uji)",
                    jenjang="S1",
                )
            )
            with pytest.raises(IntegrityError):
                await session.commit()
            await session.rollback()

            # 5. Deleting fakultas referenced by program_studi must fail (ON DELETE RESTRICT)
            with pytest.raises(IntegrityError):
                await session.execute(delete(Fakultas).where(Fakultas.id == fak_id))
                await session.commit()
            await session.rollback()

            # Clean up fixture rows in child-first order
            await session.execute(delete(LokasiKejadian))
            await session.execute(delete(ProgramStudi))
            await session.execute(delete(Fakultas))
            await session.commit()

    asyncio.run(_verify())


@pytest.mark.integration
def test_profil_mahasiswa_and_super_admin_rbac_foundation(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """Verify ProfilMahasiswa 1:1 relation and super_admin ENUM + granular RBAC permissions."""

    async def _verify() -> None:
        async with isolated_test_db.session_factory() as session:
            # 1. Verify super_admin & koordinator granular permissions in DB (post-1a2b3c4d5e05)
            super_role = (
                await session.execute(
                    select(Role)
                    .options(selectinload(Role.permissions))
                    .where(Role.kode == PeranPengguna.SUPER_ADMIN.value)
                )
            ).scalar_one()
            super_perm_codes = {p.kode for p in super_role.permissions if p.is_active}
            assert super_perm_codes == {PermissionCode.USER_MANAGE.value}
            # Separation of duties: super_admin has zero Commission I operational or form master permissions
            assert PermissionCode.MASTER_FAKULTAS_MANAGE.value not in super_perm_codes
            assert PermissionCode.MASTER_PRODI_MANAGE.value not in super_perm_codes
            assert PermissionCode.MASTER_LOKASI_MANAGE.value not in super_perm_codes
            assert PermissionCode.MASTER_KATEGORI_MANAGE.value not in super_perm_codes
            assert PermissionCode.ASPIRATION_VERIFY.value not in super_perm_codes
            assert PermissionCode.CLASSIFICATION_VALIDATE.value not in super_perm_codes
            assert PermissionCode.ADVOCACY_MANAGE.value not in super_perm_codes

            koor_role = (
                await session.execute(
                    select(Role)
                    .options(selectinload(Role.permissions))
                    .where(Role.kode == PeranPengguna.KOORDINATOR.value)
                )
            ).scalar_one()
            koor_perm_codes = {p.kode for p in koor_role.permissions if p.is_active}
            assert {
                PermissionCode.MASTER_FAKULTAS_MANAGE.value,
                PermissionCode.MASTER_PRODI_MANAGE.value,
                PermissionCode.MASTER_LOKASI_MANAGE.value,
                PermissionCode.MASTER_KATEGORI_MANAGE.value,
            }.issubset(koor_perm_codes)
            assert PermissionCode.USER_MANAGE.value not in koor_perm_codes

            # 2. Verify super_admin user can be stored in pengguna.peran ENUM & resolves rbac_role
            sa_email = "wave41.superadmin@dpm.ums.ac.id"
            sa_user = Pengguna(
                nama="Super Admin Uji",
                email=sa_email,
                kata_sandi=hash_password("SuperAdmin!2026"),
                peran=PeranPengguna.SUPER_ADMIN,
                nomor_induk="SA-WAVE41-001",
                status_aktif=True,
            )
            session.add(sa_user)
            await session.flush()

            reloaded_sa = (
                await session.execute(
                    select(Pengguna)
                    .options(selectinload(Pengguna.rbac_role).selectinload(Role.permissions))
                    .where(Pengguna.id == sa_user.id)
                )
            ).scalar_one()
            assert reloaded_sa.peran == PeranPengguna.SUPER_ADMIN
            assert reloaded_sa.rbac_role is not None
            assert reloaded_sa.rbac_role.kode == "super_admin"
            assert {p.kode for p in reloaded_sa.rbac_role.permissions} == super_perm_codes

            # 3. Verify ProfilMahasiswa 1:1 with Pengguna & nullable FK references
            fak = Fakultas(kode="FK-MHS", nama="Fakultas Teknik (Uji)")
            session.add(fak)
            await session.flush()
            prodi = ProgramStudi(fakultas_id=fak.id, nama="Teknik Elektro (Uji)", jenjang="S1")
            session.add(prodi)
            await session.flush()

            mhs_user = Pengguna(
                nama="Mahasiswa Profil Uji",
                email="d400230099@student.ums.ac.id",
                kata_sandi=hash_password("MhsPass!2026"),
                peran=PeranPengguna.MAHASISWA,
                nomor_induk="D400230099",
                status_aktif=True,
            )
            mhs_user.profil_mahasiswa = ProfilMahasiswa(
                fakultas_id=fak.id,
                program_studi_id=prodi.id,
                nomor_whatsapp="081234000099",
            )
            session.add(mhs_user)
            await session.commit()

            loaded_mhs = (
                await session.execute(
                    select(Pengguna)
                    .options(
                        selectinload(Pengguna.profil_mahasiswa).selectinload(ProfilMahasiswa.fakultas),
                        selectinload(Pengguna.profil_mahasiswa).selectinload(ProfilMahasiswa.program_studi),
                    )
                    .where(Pengguna.id == mhs_user.id)
                )
            ).scalar_one()
            assert loaded_mhs.profil_mahasiswa is not None
            assert loaded_mhs.profil_mahasiswa.fakultas.nama == "Fakultas Teknik (Uji)"
            assert loaded_mhs.profil_mahasiswa.program_studi.nama == "Teknik Elektro (Uji)"
            assert loaded_mhs.profil_mahasiswa.nomor_whatsapp == "081234000099"

            # Deleting pengguna cascades to profil_mahasiswa
            mhs_id = loaded_mhs.id
            await session.execute(delete(Pengguna).where(Pengguna.id.in_([mhs_id, sa_user.id])))
            await session.commit()

            orphan_profile = (
                await session.execute(
                    select(ProfilMahasiswa).where(ProfilMahasiswa.pengguna_id == mhs_id)
                )
            ).scalar_one_or_none()
            assert orphan_profile is None

            await session.execute(delete(ProgramStudi).where(ProgramStudi.id == prodi.id))
            await session.execute(delete(Fakultas).where(Fakultas.id == fak.id))
            await session.commit()

    asyncio.run(_verify())


@pytest.mark.integration
def test_aspirasi_phase220_columns_nullable_category_and_location_check(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """Verify nullable kategori_id, default is_publik=False, 3 location modes, CHECK, and 3 submit models."""

    async def _verify() -> None:
        async with isolated_test_db.session_factory() as session:
            student = (
                await session.execute(
                    select(Pengguna).where(
                        Pengguna.email == settings.SEED_STUDENT_EMAIL.strip().lower()
                    )
                )
            ).scalar_one()

            fak = Fakultas(kode="FKI-ASP", nama="FKI Aspirasi (Uji)")
            session.add(fak)
            await session.flush()
            fak_id = int(fak.id)
            prodi = ProgramStudi(fakultas_id=fak_id, nama="Informatika (Uji)", jenjang="S1")
            lok = LokasiKejadian(nama_gedung="Gedung I (Uji)", lantai="Lantai 3")
            session.add_all([prodi, lok])
            await session.flush()
            prodi_id = int(prodi.id)
            lok_id = int(lok.id)

            # Model 1a: Anonim tanpa login, kategori_id=NULL, lokasi terdaftar (option 1), optional WA only
            asp_1a = Aspirasi(
                kode_pelacakan="ASP-W41-0001",
                judul="Lampu koridor gedung redup saat kuliah malam",
                isi="Penerangan di koridor lantai 3 sangat minim sehingga membahayakan mahasiswa.",
                mode_identitas=ModeIdentitas.ANONIM,
                pelapor_id=None,
                kategori_id=None,
                lokasi_id=lok_id,
                lokasi_lainnya=None,
                tanggal_kejadian=date(2026, 12, 1),
                whatsapp_pelapor="081200001111",
                kode_akses_hash="1" * 64,
                kode_akses_expires_at=None,
                ip_pengirim_hash="2" * 64,
            )
            # Model 1b: Anonim dengan login, kategori_id=NULL, lokasi_lainnya (option 2), no contact
            asp_1b = Aspirasi(
                kode_pelacakan="ASP-W41-0002",
                judul="Area parkir selatan membutuhkan tambahan penerangan",
                isi="Parkiran bagian selatan kampus gelap saat hujan sore dan malam hari.",
                mode_identitas=ModeIdentitas.ANONIM,
                pelapor_id=student.id,
                kategori_id=None,
                lokasi_id=None,
                lokasi_lainnya="Area parkir selatan belakang lapangan",
                tanggal_kejadian=None,
                kode_akses_hash=None,
                ip_pengirim_hash="3" * 64,
            )
            # Model 3: Non-anonim dengan login, kategori_id=NULL, tanpa lokasi (option 3)
            asp_3 = Aspirasi(
                kode_pelacakan="ASP-W41-0003",
                judul="Kendala sinkronisasi jadwal KRS pada sistem akademik",
                isi="Tampilan jadwal KRS bentrok untuk beberapa kelas paralel semester genap.",
                mode_identitas=ModeIdentitas.TERIDENTIFIKASI,
                pelapor_id=student.id,
                nama_pelapor=student.nama,
                nim_pelapor=student.nomor_induk,
                email_pelapor=student.email,
                whatsapp_pelapor="081200003333",
                fakultas_id=fak_id,
                program_studi_id=prodi_id,
                kategori_id=None,
                lokasi_id=None,
                lokasi_lainnya=None,
                is_publik=False,
                alasan_pembatasan_publik="Menunggu kurasi verifikasi Komisi I",
                kode_akses_expires_at=datetime.now(timezone.utc) + timedelta(days=30),
            )
            session.add_all([asp_1a, asp_1b, asp_3])
            await session.commit()

            for asp in (asp_1a, asp_1b, asp_3):
                await session.refresh(asp)

            assert asp_1a.kategori_id is None
            assert asp_1a.is_publik is False
            assert asp_1a.is_anonymous is True
            assert asp_1b.pelapor_id == student.id
            assert asp_1b.is_anonymous is True
            assert asp_3.is_anonymous is False
            assert asp_3.fakultas_id == fak_id
            assert asp_3.program_studi_id == prodi_id

            # Invalid location combination (both lokasi_id AND lokasi_lainnya) -> MySQL CHECK violation
            asp_invalid_loc = Aspirasi(
                kode_pelacakan="ASP-W41-ERR1",
                judul="Kombinasi lokasi tidak sah untuk uji CHECK",
                isi="Pengujian CHECK constraint eksklusivitas lokasi di MySQL 8.",
                mode_identitas=ModeIdentitas.ANONIM,
                kategori_id=None,
                lokasi_id=lok_id,
                lokasi_lainnya="Tidak boleh terisi bersamaan",
            )
            session.add(asp_invalid_loc)
            with pytest.raises((OperationalError, IntegrityError)):
                await session.commit()
            await session.rollback()

            # Cleanup
            await session.execute(
                delete(Aspirasi).where(
                    Aspirasi.kode_pelacakan.in_(["ASP-W41-0001", "ASP-W41-0002", "ASP-W41-0003"])
                )
            )
            await session.execute(delete(LokasiKejadian).where(LokasiKejadian.id == lok_id))
            await session.execute(delete(ProgramStudi).where(ProgramStudi.id == prodi_id))
            await session.execute(delete(Fakultas).where(Fakultas.id == fak_id))
            await session.commit()

    asyncio.run(_verify())


@pytest.mark.integration
def test_alembic_wave41_roundtrip_check_and_rollback_safety_guards(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """Verify single head, zero drift, downgrade->upgrade roundtrip, and rollback data guards."""
    base_target = isolated_test_db.target
    scratch_db = "db_pengaduan_aspirasi_w41_pytest"
    scratch_url = (
        f"mysql+asyncmy://{base_target.user}:{base_target.password}"
        f"@{base_target.host}:{base_target.port}/{scratch_db}?charset=utf8mb4"
    )
    safe_target = validate_test_database_target(
        scratch_url,
        app_env="testing",
        dev_database_url=isolated_test_db.dev_database_url,
        dev_db_name=isolated_test_db.dev_db_name,
    )

    def _admin_conn():
        return pymysql.connect(
            host=safe_target.host,
            port=safe_target.port,
            user=safe_target.user,
            password=safe_target.password,
            charset="utf8mb4",
            autocommit=True,
        )

    conn = _admin_conn()
    try:
        with conn.cursor() as cur:
            cur.execute(f"DROP DATABASE IF EXISTS `{safe_target.db_name}`")
            cur.execute(
                f"CREATE DATABASE `{safe_target.db_name}` "
                "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
            )
    finally:
        conn.close()

    try:
        # 1. Single linear head == 1a2b3c4d5e09
        heads_proc = _run_alembic(["heads"], safe_target.async_url)
        assert heads_proc.returncode == 0, heads_proc.stderr
        head_lines = [line.strip() for line in heads_proc.stdout.splitlines() if line.strip()]
        assert len(head_lines) == 1
        assert head_lines[0].startswith("1a2b3c4d5e09")

        # 2. Clean upgrade from base -> 47c83f604605 -> head (simulating non-empty existing DB)
        up_old = _run_alembic(["upgrade", "47c83f604605"], safe_target.async_url)
        assert up_old.returncode == 0, f"{up_old.stdout}\n{up_old.stderr}"

        up_head = _run_alembic(["upgrade", "head"], safe_target.async_url)
        assert up_head.returncode == 0, f"{up_head.stdout}\n{up_head.stderr}"

        # 3. alembic check must report zero ORM/migration drift
        chk_proc = _run_alembic(["check"], safe_target.async_url)
        assert chk_proc.returncode == 0, f"Alembic drift detected:\n{chk_proc.stdout}\n{chk_proc.stderr}"

        # 3a-000. Reversible downgrade of 1a2b3c4d5e09 -> 1a2b3c4d5e08
        down_m9_ok = _run_alembic(["downgrade", "1a2b3c4d5e08"], safe_target.async_url)
        assert down_m9_ok.returncode == 0, f"{down_m9_ok.stdout}\n{down_m9_ok.stderr}"

        # 3a-00. Reversible downgrade of 1a2b3c4d5e08 -> 1a2b3c4d5e07
        down_m8_ok = _run_alembic(["downgrade", "1a2b3c4d5e07"], safe_target.async_url)
        assert down_m8_ok.returncode == 0, f"{down_m8_ok.stdout}\n{down_m8_ok.stderr}"

        # 3a-0. Reversible downgrade of 1a2b3c4d5e07 -> 1a2b3c4d5e06
        down_m7_ok = _run_alembic(["downgrade", "1a2b3c4d5e06"], safe_target.async_url)
        assert down_m7_ok.returncode == 0, f"{down_m7_ok.stdout}\n{down_m7_ok.stderr}"

        # 3a. Reversible downgrade of 1a2b3c4d5e06 -> 1a2b3c4d5e05
        down_m6_ok = _run_alembic(["downgrade", "1a2b3c4d5e05"], safe_target.async_url)
        assert down_m6_ok.returncode == 0, f"{down_m6_ok.stdout}\n{down_m6_ok.stderr}"

        # 3b. Reversible downgrade of 1a2b3c4d5e05 -> 1a2b3c4d5e04
        down_m5_ok = _run_alembic(["downgrade", "1a2b3c4d5e04"], safe_target.async_url)
        assert down_m5_ok.returncode == 0, f"{down_m5_ok.stdout}\n{down_m5_ok.stderr}"

        # 4. Negative guard M-04: refuse downgrade when aspirasi.kategori_id IS NULL exists
        conn = _admin_conn()
        try:
            with conn.cursor() as cur:
                cur.execute(f"USE `{safe_target.db_name}`")
                cur.execute(
                    "INSERT INTO aspirasi (kode_pelacakan, judul, isi, kategori_id) "
                    "VALUES ('ASP-GUARD-01', 'Uji Guard Rollback', 'Isi uji guard rollback M04.', NULL)"
                )
        finally:
            conn.close()

        down_m4_blocked = _run_alembic(["downgrade", "1a2b3c4d5e03"], safe_target.async_url)
        assert down_m4_blocked.returncode != 0
        assert "kategori_id NULL" in (down_m4_blocked.stdout + down_m4_blocked.stderr)

        # Remove blocker row -> M-04 downgrade succeeds cleanly
        conn = _admin_conn()
        try:
            with conn.cursor() as cur:
                cur.execute(f"USE `{safe_target.db_name}`")
                cur.execute("DELETE FROM aspirasi WHERE kode_pelacakan = 'ASP-GUARD-01'")
        finally:
            conn.close()

        down_m4_ok = _run_alembic(["downgrade", "1a2b3c4d5e03"], safe_target.async_url)
        assert down_m4_ok.returncode == 0, f"{down_m4_ok.stdout}\n{down_m4_ok.stderr}"

        # 5. Negative guard M-02: refuse downgrade when super_admin user exists
        down_m3_ok = _run_alembic(["downgrade", "1a2b3c4d5e02"], safe_target.async_url)
        assert down_m3_ok.returncode == 0, f"{down_m3_ok.stdout}\n{down_m3_ok.stderr}"

        conn = _admin_conn()
        try:
            with conn.cursor() as cur:
                cur.execute(f"USE `{safe_target.db_name}`")
                cur.execute(
                    "INSERT INTO pengguna (nama, email, kata_sandi, peran) "
                    "VALUES ('Guard SA', 'guard.sa@dpm.ums.ac.id', 'hash', 'super_admin')"
                )
        finally:
            conn.close()

        down_m2_blocked = _run_alembic(["downgrade", "1a2b3c4d5e01"], safe_target.async_url)
        assert down_m2_blocked.returncode != 0
        assert "super_admin" in (down_m2_blocked.stdout + down_m2_blocked.stderr)

        # Remove blocker user -> full downgrade back to 47c83f604605 -> upgrade back to head
        conn = _admin_conn()
        try:
            with conn.cursor() as cur:
                cur.execute(f"USE `{safe_target.db_name}`")
                cur.execute("DELETE FROM pengguna WHERE email = 'guard.sa@dpm.ums.ac.id'")
        finally:
            conn.close()

        down_base = _run_alembic(["downgrade", "47c83f604605"], safe_target.async_url)
        assert down_base.returncode == 0, f"{down_base.stdout}\n{down_base.stderr}"

        up_again = _run_alembic(["upgrade", "head"], safe_target.async_url)
        assert up_again.returncode == 0, f"{up_again.stdout}\n{up_again.stderr}"

        chk_again = _run_alembic(["check"], safe_target.async_url)
        assert chk_again.returncode == 0, f"{chk_again.stdout}\n{chk_again.stderr}"
    finally:
        conn = _admin_conn()
        try:
            with conn.cursor() as cur:
                cur.execute(f"DROP DATABASE IF EXISTS `{safe_target.db_name}`")
        finally:
            conn.close()
