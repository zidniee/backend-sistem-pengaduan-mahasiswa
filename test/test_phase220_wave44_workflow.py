"""Phase 2.2.0 Wave 4.4 tests: Commission I Aspiration & Case Handling Workflow.

Runs strictly against the isolated MySQL test DB (`db_pengaduan_aspirasi_pytest`).
Covers:
1. RBAC matrix, separation of duties (super_admin/mahasiswa/anggota denied intake), CSRF, granular perms.
2. Intake verification lifecycle (request_info -> reopen_verification -> accept / reject) & invalid transitions.
3. Promotion to operational case, SLA calculation, PIC assignment/reassignment, validation & workload advisory.
4. Case handling progress, follow-up notes, object-level PIC BOLA ownership, and `aspiration.resolve` guard.
5. Closing (`Selesai` + 30-day access code expiry), re-opening (expiry reset), and immutable history integrity.
6. Privacy protection on anonymous rows (contact isolation, search oracle prevention, internal vs public timeline).
"""

import asyncio
from contextlib import contextmanager
from datetime import date, timedelta
from typing import Iterator, Optional

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.rate_limiter import default_rate_limiter
from app.core.security import hash_access_code, hash_password
from app.models import (
    Aspirasi,
    Fakultas,
    Kategori,
    KetersediaanPengurus,
    LokasiKejadian,
    ModeIdentitas,
    Pengguna,
    PeranPengguna,
    Permission,
    ProfilPengurus,
    ProgramStudi,
    RiwayatPenugasan,
    RiwayatStatus,
    Role,
    RolePermission,
    StatusAspirasi,
    StatusVerifikasi,
)
from app.modules.aspirations.privacy import ensure_utc
from app.modules.rbac.constants import PermissionCode
from db_guard import TestDatabaseContext

pytestmark = pytest.mark.usefixtures("seeded_test_db")

_SUPER_ADMIN_EMAIL = "wave44.superadmin@dpm.ums.ac.id"
_SUPER_ADMIN_PASSWORD = "SuperAdminWave44!99"
_MEMBER2_EMAIL = "wave44.anggota2@dpm.ums.ac.id"
_MEMBER2_PASSWORD = "AnggotaTwoWave44!99"
_INACTIVE_MEMBER_EMAIL = "wave44.inactive@dpm.ums.ac.id"
_INACTIVE_MEMBER_PASSWORD = "InactiveWave44!99"


def _reset_limiter() -> None:
    asyncio.run(default_rate_limiter.reset())


def _login_and_csrf(client: TestClient, identifier: str, password: str) -> str:
    res = client.post(
        "/api/v1/auth/login",
        json={"identifier": identifier, "password": password},
    )
    assert res.status_code == 200, res.text
    csrf_val = client.cookies.get(settings.CSRF_COOKIE_NAME)
    assert csrf_val
    return csrf_val


def _csrf_headers(csrf_token: str) -> dict[str, str]:
    return {
        settings.CSRF_HEADER_NAME: csrf_token,
        "Origin": "http://localhost:3000",
    }


def _cleanup_wave44_data(isolated_test_db: TestDatabaseContext) -> None:
    async def _op(session: AsyncSession) -> None:
        async with session.begin():
            await session.execute(delete(RiwayatPenugasan))
            await session.execute(delete(RiwayatStatus))
            await session.execute(delete(Aspirasi))
            await session.execute(delete(ProgramStudi))
            await session.execute(delete(Fakultas))
            await session.execute(delete(LokasiKejadian))
            await session.execute(
                delete(Pengguna).where(
                    Pengguna.email.in_(
                        [
                            _SUPER_ADMIN_EMAIL,
                            _MEMBER2_EMAIL,
                            _INACTIVE_MEMBER_EMAIL,
                        ]
                    )
                )
            )

    isolated_test_db.run_sync(_op)


def _seed_extra_users(isolated_test_db: TestDatabaseContext) -> dict[str, int]:
    async def _op(session: AsyncSession) -> dict[str, int]:
        async with session.begin():
            koor = (
                await session.execute(
                    select(Pengguna).where(
                        Pengguna.email == settings.SEED_COORDINATOR_EMAIL.strip().lower()
                    )
                )
            ).scalar_one()
            member1 = (
                await session.execute(
                    select(Pengguna).where(
                        Pengguna.email == settings.SEED_MEMBER_EMAIL.strip().lower()
                    )
                )
            ).scalar_one()
            student = (
                await session.execute(
                    select(Pengguna).where(
                        Pengguna.email == settings.SEED_STUDENT_EMAIL.strip().lower()
                    )
                )
            ).scalar_one()

            sa_user = Pengguna(
                nama="Super Admin Uji Wave 4.4",
                email=_SUPER_ADMIN_EMAIL,
                kata_sandi=hash_password(_SUPER_ADMIN_PASSWORD),
                peran=PeranPengguna.SUPER_ADMIN,
                nomor_induk="SA440001",
                status_aktif=True,
            )
            member2 = Pengguna(
                nama="Anggota Kedua Komisi I",
                email=_MEMBER2_EMAIL,
                kata_sandi=hash_password(_MEMBER2_PASSWORD),
                peran=PeranPengguna.ANGGOTA,
                nomor_induk="W44ANGGOTA2",
                status_aktif=True,
            )
            member2.profil_pengurus = ProfilPengurus(
                komisi="Komisi I (Advokasi & Pengawasan)",
                jabatan="Anggota Komisi I — Bidang Fasilitas",
                ketersediaan=KetersediaanPengurus.CUTI_SIDANG,
                kapasitas_maksimal=1,
            )
            inactive_member = Pengguna(
                nama="Anggota Nonaktif Komisi I",
                email=_INACTIVE_MEMBER_EMAIL,
                kata_sandi=hash_password(_INACTIVE_MEMBER_PASSWORD),
                peran=PeranPengguna.ANGGOTA,
                nomor_induk="W44INACTIVE",
                status_aktif=False,
            )
            session.add_all([sa_user, member2, inactive_member])
            await session.flush()
            return {
                "koordinator": int(koor.id),
                "anggota1": int(member1.id),
                "anggota2": int(member2.id),
                "inactive_anggota": int(inactive_member.id),
                "mahasiswa": int(student.id),
                "super_admin": int(sa_user.id),
            }

    return isolated_test_db.run_sync(_op)


def _create_aspiration(
    isolated_test_db: TestDatabaseContext,
    *,
    kode_pelacakan: str,
    judul: str = "Lampu koridor lantai dua mati total sejak kemarin",
    isi: str = "Penerangan di koridor gedung perkuliahan padam dan mengganggu aktivitas belajar malam.",
    mode_identitas: ModeIdentitas = ModeIdentitas.TERIDENTIFIKASI,
    nama_pelapor: Optional[str] = "Budi Santoso",
    nim_pelapor: Optional[str] = "L200230001",
    email_pelapor: Optional[str] = "l200230001@student.ums.ac.id",
    whatsapp_pelapor: Optional[str] = "081234567890",
    raw_access_code: Optional[str] = None,
    fakultas_id: Optional[int] = None,
    program_studi_id: Optional[int] = None,
) -> int:
    async def _op(session: AsyncSession) -> int:
        async with session.begin():
            asp = Aspirasi(
                kode_pelacakan=kode_pelacakan,
                judul=judul,
                isi=isi,
                mode_identitas=mode_identitas,
                nama_pelapor=nama_pelapor,
                nim_pelapor=nim_pelapor,
                email_pelapor=email_pelapor,
                whatsapp_pelapor=whatsapp_pelapor,
                fakultas_id=fakultas_id,
                program_studi_id=program_studi_id,
                kategori_id=None,
                is_publik=False,
                status=StatusAspirasi.DITERIMA,
                status_verifikasi=StatusVerifikasi.MENUNGGU_VERIFIKASI,
                kode_akses_hash=hash_access_code(raw_access_code) if raw_access_code else None,
            )
            session.add(asp)
            await session.flush()
            session.add(
                RiwayatStatus(
                    aspirasi_id=asp.id,
                    pengguna_id=None,
                    status=StatusAspirasi.DITERIMA,
                    status_verifikasi=StatusVerifikasi.MENUNGGU_VERIFIKASI.value,
                    aksi_label="Aspirasi Diterima",
                    catatan_publik="Aspirasi berhasil diterima dan masuk ke antrean verifikasi Komisi I DPM UMS.",
                    tampil_publik=True,
                )
            )
            await session.flush()
            return int(asp.id)

    return isolated_test_db.run_sync(_op)


async def _toggle_role_permission(
    session: AsyncSession,
    *,
    role_code: str,
    perm_code: str,
    do_grant: bool,
) -> bool:
    async with session.begin():
        role_row = (
            await session.execute(select(Role).where(Role.kode == role_code))
        ).scalar_one()
        perm_row = (
            await session.execute(select(Permission).where(Permission.kode == perm_code))
        ).scalar_one()
        existing = (
            await session.execute(
                select(RolePermission).where(
                    RolePermission.role_id == role_row.id,
                    RolePermission.permission_id == perm_row.id,
                )
            )
        ).scalar_one_or_none()
        if do_grant and existing is None:
            session.add(RolePermission(role_id=role_row.id, permission_id=perm_row.id))
            return True
        if not do_grant and existing is not None:
            await session.delete(existing)
            return True
        return False


@contextmanager
def _temp_role_permission(
    isolated_test_db: TestDatabaseContext,
    *,
    role_code: str,
    perm_code: str,
    grant: bool,
) -> Iterator[None]:
    changed = isolated_test_db.run_sync(
        lambda s: _toggle_role_permission(s, role_code=role_code, perm_code=perm_code, do_grant=grant)
    )
    try:
        yield
    finally:
        if changed:
            isolated_test_db.run_sync(
                lambda s: _toggle_role_permission(
                    s, role_code=role_code, perm_code=perm_code, do_grant=not grant
                )
            )


# ===========================================================================
# 1. Authorization Matrix, Separation of Duties & CSRF
# ===========================================================================


def test_wave44_authorization_matrix_and_isolation(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """Verify mahasiswa & super_admin denied all workflow routes, anggota restricted, CSRF & granular RBAC."""
    _reset_limiter()
    _cleanup_wave44_data(isolated_test_db)
    _seed_extra_users(isolated_test_db)
    asp_id = _create_aspiration(isolated_test_db, kode_pelacakan="ASP-UMS-2026-W44AUTH1")
    app = isolated_test_db.create_app()

    try:
        # 1. Unauthenticated -> 401
        with TestClient(app) as anon_client:
            for path in (
                "/api/v1/dashboard/aspirations",
                f"/api/v1/dashboard/aspirations/{asp_id}",
                "/api/v1/dashboard/cases",
                f"/api/v1/dashboard/cases/{asp_id}",
                f"/api/v1/dashboard/cases/{asp_id}/history",
            ):
                r = anon_client.get(path)
                assert r.status_code == 401, path
                assert r.json()["code"] == "UNAUTHENTICATED"

        # 2. mahasiswa & super_admin -> 403 FORBIDDEN_PERMISSION on ALL workflow endpoints
        for email, password in (
            (settings.SEED_STUDENT_EMAIL, settings.SEED_STUDENT_PASSWORD),
            (_SUPER_ADMIN_EMAIL, _SUPER_ADMIN_PASSWORD),
        ):
            _reset_limiter()
            with TestClient(app) as denied_client:
                csrf = _login_and_csrf(denied_client, email, password)
                headers = _csrf_headers(csrf)
                assert denied_client.get("/api/v1/dashboard/aspirations").status_code == 403
                assert denied_client.get(f"/api/v1/dashboard/aspirations/{asp_id}").status_code == 403
                assert (
                    denied_client.patch(
                        f"/api/v1/dashboard/aspirations/{asp_id}",
                        headers=headers,
                        json={"action": "accept"},
                    ).status_code
                    == 403
                )
                assert (
                    denied_client.post(
                        f"/api/v1/dashboard/aspirations/{asp_id}/promote",
                        headers=headers,
                        json={},
                    ).status_code
                    == 403
                )
                assert denied_client.get("/api/v1/dashboard/cases").status_code == 403
                assert denied_client.get(f"/api/v1/dashboard/cases/{asp_id}").status_code == 403
                assert (
                    denied_client.post(
                        f"/api/v1/dashboard/cases/{asp_id}/assign",
                        headers=headers,
                        json={"penanggung_jawab_id": 1},
                    ).status_code
                    == 403
                )
                assert (
                    denied_client.patch(
                        f"/api/v1/dashboard/cases/{asp_id}",
                        headers=headers,
                        json={"catatan": "Percobaan akses tidak sah"},
                    ).status_code
                    == 403
                )

        # 3. anggota -> denied intake/verify/promote/assign (403), allowed own cases list (200)
        _reset_limiter()
        with TestClient(app) as member_client:
            csrf = _login_and_csrf(
                member_client,
                settings.SEED_MEMBER_EMAIL,
                settings.SEED_MEMBER_PASSWORD,
            )
            headers = _csrf_headers(csrf)
            assert member_client.get("/api/v1/dashboard/aspirations").status_code == 403
            assert member_client.get(f"/api/v1/dashboard/aspirations/{asp_id}").status_code == 403
            assert (
                member_client.patch(
                    f"/api/v1/dashboard/aspirations/{asp_id}",
                    headers=headers,
                    json={"action": "accept"},
                ).status_code
                == 403
            )
            assert (
                member_client.post(
                    f"/api/v1/dashboard/aspirations/{asp_id}/promote",
                    headers=headers,
                    json={},
                ).status_code
                == 403
            )
            assert (
                member_client.post(
                    f"/api/v1/dashboard/cases/{asp_id}/assign",
                    headers=headers,
                    json={"penanggung_jawab_id": 1},
                ).status_code
                == 403
            )
            r_cases = member_client.get("/api/v1/dashboard/cases")
            assert r_cases.status_code == 200
            assert r_cases.json()["data"] == []
            assert r_cases.json()["meta"]["total_items"] == 0
            assert r_cases.json()["meta"]["total_pages"] == 0
            assert r_cases.json()["meta"]["has_next"] is False
            assert r_cases.json()["meta"]["has_prev"] is False

        # 4. koordinator -> CSRF required on mutation & granular permission revocation respected
        _reset_limiter()
        with TestClient(app) as koor_client:
            csrf = _login_and_csrf(
                koor_client,
                settings.SEED_COORDINATOR_EMAIL,
                settings.SEED_COORDINATOR_PASSWORD,
            )
            # Missing CSRF -> 403 CSRF_VALIDATION_FAILED
            r_no_csrf = koor_client.patch(
                f"/api/v1/dashboard/aspirations/{asp_id}",
                json={"action": "accept"},
            )
            assert r_no_csrf.status_code == 403
            assert r_no_csrf.json()["code"] == "CSRF_VALIDATION_FAILED"

            # Revoking aspiration.verify blocks PATCH verify while GET list still succeeds
            with _temp_role_permission(
                isolated_test_db,
                role_code=PeranPengguna.KOORDINATOR.value,
                perm_code=PermissionCode.ASPIRATION_VERIFY.value,
                grant=False,
            ):
                assert koor_client.get("/api/v1/dashboard/aspirations").status_code == 200
                r_denied_verify = koor_client.patch(
                    f"/api/v1/dashboard/aspirations/{asp_id}",
                    headers=_csrf_headers(csrf),
                    json={"action": "accept"},
                )
                assert r_denied_verify.status_code == 403
                assert r_denied_verify.json()["code"] == "FORBIDDEN_PERMISSION"
    finally:
        _cleanup_wave44_data(isolated_test_db)


# ===========================================================================
# 2. Intake Verification Lifecycle, Publication Curation & Invalid Transitions
# ===========================================================================


def test_wave44_intake_verification_lifecycle_and_invalid_transitions(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """Verify request_info -> reopen_verification -> accept, reject rules, is_publik sync, and 409 guards."""
    _reset_limiter()
    _cleanup_wave44_data(isolated_test_db)
    asp_ok_id = _create_aspiration(isolated_test_db, kode_pelacakan="ASP-UMS-2026-W44VER01")
    asp_rej_id = _create_aspiration(isolated_test_db, kode_pelacakan="ASP-UMS-2026-W44REJ01")
    app = isolated_test_db.create_app()

    try:
        with TestClient(app) as client:
            csrf = _login_and_csrf(
                client,
                settings.SEED_COORDINATOR_EMAIL,
                settings.SEED_COORDINATOR_PASSWORD,
            )
            headers = _csrf_headers(csrf)

            # Pick an active seeded category ID
            cats = client.get("/api/v1/meta/categories").json()["categories"]
            cat_id = cats[0]["id"]

            # 1. request_info requires catatan >= 5 chars
            assert (
                client.patch(
                    f"/api/v1/dashboard/aspirations/{asp_ok_id}",
                    headers=headers,
                    json={"action": "request_info", "catatan": "abc"},
                ).status_code
                == 422
            )

            # Invalid transition: reopen_verification from menunggu_verifikasi -> 409
            r_bad_reopen = client.patch(
                f"/api/v1/dashboard/aspirations/{asp_ok_id}",
                headers=headers,
                json={"action": "reopen_verification"},
            )
            assert r_bad_reopen.status_code == 409
            assert r_bad_reopen.json()["code"] == "INVALID_WORKFLOW_TRANSITION"

            # Valid: menunggu_verifikasi -> butuh_info
            r_info = client.patch(
                f"/api/v1/dashboard/aspirations/{asp_ok_id}",
                headers=headers,
                json={
                    "action": "request_info",
                    "catatan": "Mohon sertakan nomor ruang kuliah yang lampunya padam.",
                },
            )
            assert r_info.status_code == 200, r_info.text
            assert r_info.json()["item"]["status_verifikasi"] == "butuh_info"
            assert r_info.json()["item"]["status"] == "Diterima"
            assert r_info.json()["item"]["direspons_pertama_pada"] is not None

            # Valid: butuh_info -> menunggu_verifikasi (reopen_verification)
            r_reopen = client.patch(
                f"/api/v1/dashboard/aspirations/{asp_ok_id}",
                headers=headers,
                json={
                    "action": "reopen_verification",
                    "catatan": "Klarifikasi pelapor diterima; dikembalikan untuk verifikasi akhir.",
                },
            )
            assert r_reopen.status_code == 200
            assert r_reopen.json()["item"]["status_verifikasi"] == "menunggu_verifikasi"

            # Valid: menunggu_verifikasi -> diterima + set kategori + is_publik=True
            r_acc = client.patch(
                f"/api/v1/dashboard/aspirations/{asp_ok_id}",
                headers=headers,
                json={
                    "action": "accept",
                    "kategori_id": cat_id,
                    "urgensi": "Tinggi",
                    "is_publik": True,
                    "catatan": "Aspirasi terverifikasi dan disetujui untuk dipublikasikan.",
                },
            )
            assert r_acc.status_code == 200, r_acc.text
            acc_body = r_acc.json()
            assert acc_body["item"]["status_verifikasi"] == "diterima"
            assert acc_body["item"]["kategori_id"] == cat_id
            assert acc_body["item"]["urgensi"] == "Tinggi"
            assert acc_body["item"]["is_publik"] is True
            assert acc_body["item"]["diverifikasi_oleh"] is not None
            assert len(acc_body["riwayat_status"]) == 4  # initial + request_info + reopen + accept

            # Published aspiration now visible in public feed GET /api/v1/public/aspirations
            pub_feed = client.get("/api/v1/public/aspirations").json()["data"]
            assert any(item["kode_pelacakan"] == "ASP-UMS-2026-W44VER01" for item in pub_feed)

            # 2. Reject requires alasan_penolakan >= 10 chars & blocks is_publik=True
            assert (
                client.patch(
                    f"/api/v1/dashboard/aspirations/{asp_rej_id}",
                    headers=headers,
                    json={"action": "reject", "alasan_penolakan": "terlalu"},
                ).status_code
                == 422
            )
            r_rej = client.patch(
                f"/api/v1/dashboard/aspirations/{asp_rej_id}",
                headers=headers,
                json={
                    "action": "reject",
                    "alasan_penolakan": "Aspirasi duplikat dan tidak berada dalam lingkup kewenangan kampus.",
                },
            )
            assert r_rej.status_code == 200, r_rej.text
            assert r_rej.json()["item"]["status_verifikasi"] == "ditolak"
            assert r_rej.json()["item"]["status"] == "Ditolak"
            assert r_rej.json()["item"]["is_publik"] is False

            # Cannot verify, publish, or promote a rejected aspiration -> 409
            assert (
                client.patch(
                    f"/api/v1/dashboard/aspirations/{asp_rej_id}",
                    headers=headers,
                    json={"action": "accept"},
                ).status_code
                == 409
            )
            assert (
                client.patch(
                    f"/api/v1/dashboard/aspirations/{asp_rej_id}",
                    headers=headers,
                    json={"is_publik": True},
                ).status_code
                == 409
            )
            assert (
                client.post(
                    f"/api/v1/dashboard/aspirations/{asp_rej_id}/promote",
                    headers=headers,
                    json={},
                ).status_code
                == 409
            )
    finally:
        _cleanup_wave44_data(isolated_test_db)


# ===========================================================================
# 3. Promotion to Case, SLA, PIC Assignment, Reassignment & Validation
# ===========================================================================


def test_wave44_promote_pic_assignment_reassignment_and_validation(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """Verify promote -> SLA + unique nomor_kasus, PIC role/status checks, reassignment, and advisory."""
    _reset_limiter()
    _cleanup_wave44_data(isolated_test_db)
    ids = _seed_extra_users(isolated_test_db)
    asp_id = _create_aspiration(isolated_test_db, kode_pelacakan="ASP-UMS-2026-W44PRO01")
    unpromoted_id = _create_aspiration(isolated_test_db, kode_pelacakan="ASP-UMS-2026-W44UNP01")
    app = isolated_test_db.create_app()

    try:
        with TestClient(app) as client:
            csrf = _login_and_csrf(
                client,
                settings.SEED_COORDINATOR_EMAIL,
                settings.SEED_COORDINATOR_PASSWORD,
            )
            headers = _csrf_headers(csrf)

            # Assigning PIC on an unpromoted aspiration -> 409 CASE_NOT_PROMOTED
            r_unp = client.post(
                f"/api/v1/dashboard/cases/{unpromoted_id}/assign",
                headers=headers,
                json={"penanggung_jawab_id": ids["anggota1"]},
            )
            assert r_unp.status_code == 409
            assert r_unp.json()["code"] == "CASE_NOT_PROMOTED"

            # Promote with category (SLA derived from category) & initial PIC anggota1
            cats = client.get("/api/v1/meta/categories").json()["categories"]
            cat = cats[0]
            due_date = (date.today() + timedelta(days=3)).isoformat()

            r_prom = client.post(
                f"/api/v1/dashboard/aspirations/{asp_id}/promote",
                headers=headers,
                json={
                    "kategori_id": cat["id"],
                    "urgensi": "Tinggi",
                    "penanggung_jawab_id": ids["anggota1"],
                    "tenggat_tugas": due_date,
                    "catatan_penugasan": "Segera lakukan pengecekan lapangan bersama pengelola gedung.",
                },
            )
            assert r_prom.status_code == 200, r_prom.text
            prom = r_prom.json()
            assert prom["item"]["nomor_kasus"].startswith("KAS-K1-")
            assert prom["item"]["status_verifikasi"] == "diteruskan_kasus"
            assert prom["item"]["status"] == "Ditinjau"
            assert prom["item"]["tenggat_sla"] is not None
            assert prom["item"]["penanggung_jawab"]["id"] == ids["anggota1"]
            assert len(prom["riwayat_penugasan"]) == 1
            assert prom["riwayat_penugasan"][0]["pic_sebelumnya"] is None
            assert prom["riwayat_penugasan"][0]["pic_baru"]["id"] == ids["anggota1"]

            # Double promotion -> 409 CASE_ALREADY_PROMOTED
            r_dup_prom = client.post(
                f"/api/v1/dashboard/aspirations/{asp_id}/promote",
                headers=headers,
                json={},
            )
            assert r_dup_prom.status_code == 409
            assert r_dup_prom.json()["code"] == "CASE_ALREADY_PROMOTED"

            # Cannot verify/reject an already promoted aspiration -> 409
            assert (
                client.patch(
                    f"/api/v1/dashboard/aspirations/{asp_id}",
                    headers=headers,
                    json={"action": "reject", "alasan_penolakan": "Tidak boleh menolak kasus yang sudah dipromosikan."},
                ).status_code
                == 409
            )

            # Invalid PIC validations
            assert (
                client.post(
                    f"/api/v1/dashboard/cases/{asp_id}/assign",
                    headers=headers,
                    json={"penanggung_jawab_id": 999999},
                ).json()["code"]
                == "PIC_NOT_FOUND"
            )
            assert (
                client.post(
                    f"/api/v1/dashboard/cases/{asp_id}/assign",
                    headers=headers,
                    json={"penanggung_jawab_id": ids["mahasiswa"]},
                ).json()["code"]
                == "INVALID_PIC_ROLE"
            )
            assert (
                client.post(
                    f"/api/v1/dashboard/cases/{asp_id}/assign",
                    headers=headers,
                    json={"penanggung_jawab_id": ids["super_admin"]},
                ).json()["code"]
                == "INVALID_PIC_ROLE"
            )
            assert (
                client.post(
                    f"/api/v1/dashboard/cases/{asp_id}/assign",
                    headers=headers,
                    json={"penanggung_jawab_id": ids["inactive_anggota"]},
                ).json()["code"]
                == "PIC_INACTIVE"
            )
            # Reassigning to same active PIC -> 409 PIC_ALREADY_ASSIGNED
            assert (
                client.post(
                    f"/api/v1/dashboard/cases/{asp_id}/assign",
                    headers=headers,
                    json={"penanggung_jawab_id": ids["anggota1"]},
                ).json()["code"]
                == "PIC_ALREADY_ASSIGNED"
            )

            # Valid reassignment to anggota2 (who is cuti_sidang -> workload_advisory warns non-blocking)
            r_reas = client.post(
                f"/api/v1/dashboard/cases/{asp_id}/assign",
                headers=headers,
                json={
                    "penanggung_jawab_id": ids["anggota2"],
                    "catatan": "Dialihkan karena anggota pertama sedang fokus advokasi UKT.",
                },
            )
            assert r_reas.status_code == 200, r_reas.text
            reas = r_reas.json()
            assert reas["item"]["penanggung_jawab"]["id"] == ids["anggota2"]
            assert reas["assignment"]["pic_sebelumnya"]["id"] == ids["anggota1"]
            assert reas["assignment"]["pic_baru"]["id"] == ids["anggota2"]
            assert reas["workload_advisory"]["ketersediaan"] == "cuti_sidang"
            assert reas["workload_advisory"]["peringatan"] is not None
    finally:
        _cleanup_wave44_data(isolated_test_db)


# ===========================================================================
# 4. Case Handling Progress, BOLA PIC Ownership & `aspiration.resolve` Guard
# ===========================================================================


def test_wave44_case_handling_bola_pic_ownership_and_resolve_least_privilege(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """Verify PIC BOLA isolation, legal progress updates, forbidden transitions, and resolve restriction."""
    _reset_limiter()
    _cleanup_wave44_data(isolated_test_db)
    ids = _seed_extra_users(isolated_test_db)
    case_a_id = _create_aspiration(isolated_test_db, kode_pelacakan="ASP-UMS-2026-W44BOLA1")
    case_b_id = _create_aspiration(isolated_test_db, kode_pelacakan="ASP-UMS-2026-W44BOLA2")
    app = isolated_test_db.create_app()

    try:
        # Koordinator promotes Case A -> anggota1 and Case B -> anggota2
        with TestClient(app) as koor_client:
            csrf = _login_and_csrf(
                koor_client,
                settings.SEED_COORDINATOR_EMAIL,
                settings.SEED_COORDINATOR_PASSWORD,
            )
            headers = _csrf_headers(csrf)
            assert (
                koor_client.post(
                    f"/api/v1/dashboard/aspirations/{case_a_id}/promote",
                    headers=headers,
                    json={"penanggung_jawab_id": ids["anggota1"]},
                ).status_code
                == 200
            )
            assert (
                koor_client.post(
                    f"/api/v1/dashboard/aspirations/{case_b_id}/promote",
                    headers=headers,
                    json={"penanggung_jawab_id": ids["anggota2"]},
                ).status_code
                == 200
            )

        # Anggota 1 tests BOLA & progress workflow
        _reset_limiter()
        with TestClient(app) as a1_client:
            csrf = _login_and_csrf(
                a1_client,
                settings.SEED_MEMBER_EMAIL,
                settings.SEED_MEMBER_PASSWORD,
            )
            headers = _csrf_headers(csrf)

            # 1. List cases returns ONLY Case A
            r_list = a1_client.get("/api/v1/dashboard/cases")
            assert r_list.status_code == 200
            assert [item["id"] for item in r_list.json()["data"]] == [case_a_id]

            # 2. Attempting to query another PIC or unassigned -> 403 FORBIDDEN_CASE_OWNER
            assert (
                a1_client.get(
                    "/api/v1/dashboard/cases",
                    params={"penanggung_jawab_id": ids["anggota2"]},
                ).json()["code"]
                == "FORBIDDEN_CASE_OWNER"
            )
            assert (
                a1_client.get(
                    "/api/v1/dashboard/cases",
                    params={"unassigned": "true"},
                ).json()["code"]
                == "FORBIDDEN_CASE_OWNER"
            )

            # 3. Accessing Case B detail, history, or update -> 403 FORBIDDEN_CASE_OWNER
            assert a1_client.get(f"/api/v1/dashboard/cases/{case_b_id}").json()["code"] == "FORBIDDEN_CASE_OWNER"
            assert (
                a1_client.get(f"/api/v1/dashboard/cases/{case_b_id}/history").json()["code"]
                == "FORBIDDEN_CASE_OWNER"
            )
            assert (
                a1_client.patch(
                    f"/api/v1/dashboard/cases/{case_b_id}",
                    headers=headers,
                    json={"catatan": "Percobaan ubah kasus milik anggota lain"},
                ).json()["code"]
                == "FORBIDDEN_CASE_OWNER"
            )

            # 4. Legal progress transitions on own Case A: Ditinjau -> Ditindaklanjuti -> Menunggu Tanggapan -> Ditindaklanjuti
            r_step1 = a1_client.patch(
                f"/api/v1/dashboard/cases/{case_a_id}",
                headers=headers,
                json={
                    "status": "Ditindaklanjuti",
                    "catatan": "Telah melakukan koordinasi awal dengan staf pemeliharaan gedung.",
                },
            )
            assert r_step1.status_code == 200, r_step1.text
            assert r_step1.json()["item"]["status"] == "Ditindaklanjuti"

            # Follow-up note without status change succeeds
            r_note = a1_client.patch(
                f"/api/v1/dashboard/cases/{case_a_id}",
                headers=headers,
                json={
                    "catatan": "Catatan internal: teknisi menjadwalkan pengecekan panel besok pagi.",
                    "tampil_publik": False,
                },
            )
            assert r_note.status_code == 200
            assert r_note.json()["item"]["status"] == "Ditindaklanjuti"

            r_step2 = a1_client.patch(
                f"/api/v1/dashboard/cases/{case_a_id}",
                headers=headers,
                json={
                    "status": "Menunggu Tanggapan",
                    "catatan": "Surat tindak lanjut telah disampaikan, menunggu respons resmi unit.",
                },
            )
            assert r_step2.status_code == 200
            assert r_step2.json()["item"]["status"] == "Menunggu Tanggapan"

            r_step3 = a1_client.patch(
                f"/api/v1/dashboard/cases/{case_a_id}",
                headers=headers,
                json={
                    "status": "Ditindaklanjuti",
                    "catatan": "Respons unit diterima; perbaikan mulai dilakukan hari ini.",
                },
            )
            assert r_step3.status_code == 200
            assert r_step3.json()["item"]["status"] == "Ditindaklanjuti"

            # 5. Forbidden backward transition: Ditindaklanjuti -> Ditinjau / Ditolak -> 409
            assert (
                a1_client.patch(
                    f"/api/v1/dashboard/cases/{case_a_id}",
                    headers=headers,
                    json={"status": "Ditinjau", "catatan": "Kembali ke ditinjau tidak sah"},
                ).json()["code"]
                == "INVALID_WORKFLOW_TRANSITION"
            )
            assert (
                a1_client.patch(
                    f"/api/v1/dashboard/cases/{case_a_id}",
                    headers=headers,
                    json={"status": "Ditolak", "catatan": "Menolak kasus operasional tidak sah"},
                ).json()["code"]
                == "INVALID_WORKFLOW_TRANSITION"
            )

            # 6. Least privilege (`aspiration.resolve`): anggota1 CANNOT close, escalate, change urgency, or publish own case!
            for forbidden_payload in (
                {"status": "Selesai", "hasil_akhir": "Mencoba menutup kasus tanpa hak aspiration.resolve."},
                {"urgensi": "Kritis"},
                {"dieskalasi": True, "tujuan_eskalasi": "Wakil Rektor II"},
                {"is_publik": True},
            ):
                r_forb = a1_client.patch(
                    f"/api/v1/dashboard/cases/{case_a_id}",
                    headers=headers,
                    json=forbidden_payload,
                )
                assert r_forb.status_code == 403, (forbidden_payload, r_forb.text)
                assert r_forb.json()["code"] == "FORBIDDEN_PERMISSION"
    finally:
        _cleanup_wave44_data(isolated_test_db)


# ===========================================================================
# 5. Resolution (`Selesai` + 30d Expiry), Re-open & Immutable History Integrity
# ===========================================================================


def test_wave44_resolution_reopen_access_code_expiry_and_history_integrity(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """Verify closing sets `selesai_pada + 30d` expiry, reopen resets expiry, and history is append-only."""
    _reset_limiter()
    _cleanup_wave44_data(isolated_test_db)
    ids = _seed_extra_users(isolated_test_db)
    raw_code = "Wave44SecretTrackCode!2026"
    case_id = _create_aspiration(
        isolated_test_db,
        kode_pelacakan="ASP-UMS-2026-W44RES01",
        raw_access_code=raw_code,
    )
    app = isolated_test_db.create_app()

    try:
        with TestClient(app) as client:
            csrf = _login_and_csrf(
                client,
                settings.SEED_COORDINATOR_EMAIL,
                settings.SEED_COORDINATOR_PASSWORD,
            )
            headers = _csrf_headers(csrf)

            # Promote + assign PIC
            assert (
                client.post(
                    f"/api/v1/dashboard/aspirations/{case_id}/promote",
                    headers=headers,
                    json={"penanggung_jawab_id": ids["anggota1"]},
                ).status_code
                == 200
            )

            # Koordinator can escalate & update urgency
            r_esc = client.patch(
                f"/api/v1/dashboard/cases/{case_id}",
                headers=headers,
                json={
                    "urgensi": "Kritis",
                    "dieskalasi": True,
                    "tujuan_eskalasi": "Biro Administrasi Umum",
                    "catatan": "Dieskalasi karena menyangkut keselamatan mahasiswa malam hari.",
                },
            )
            assert r_esc.status_code == 200
            assert r_esc.json()["item"]["dieskalasi"] is True
            assert r_esc.json()["item"]["urgensi"] == "Kritis"

            # Closing without hasil_akhir >= 10 -> 422
            assert (
                client.patch(
                    f"/api/v1/dashboard/cases/{case_id}",
                    headers=headers,
                    json={"status": "Selesai", "hasil_akhir": "Selesai"},
                ).status_code
                == 422
            )

            # Close case (`Selesai`) -> sets selesai_pada & kode_akses_expires_at = selesai_pada + 30 days
            r_close = client.patch(
                f"/api/v1/dashboard/cases/{case_id}",
                headers=headers,
                json={
                    "status": "Selesai",
                    "hasil_akhir": "Seluruh lampu koridor lantai dua telah diganti dan berfungsi normal.",
                },
            )
            assert r_close.status_code == 200, r_close.text
            assert r_close.json()["item"]["status"] == "Selesai"
            assert r_close.json()["item"]["selesai_pada"] is not None

            async def _fetch_expiry(session: AsyncSession):
                row = (
                    await session.execute(select(Aspirasi).where(Aspirasi.id == case_id))
                ).scalar_one()
                return row.selesai_pada, row.kode_akses_expires_at

            selesai_at, expires_at = isolated_test_db.run_sync(_fetch_expiry)
            assert selesai_at is not None and expires_at is not None
            delta = ensure_utc(expires_at) - ensure_utc(selesai_at)
            assert delta == timedelta(days=settings.ACCESS_CODE_GRACE_DAYS)

            # Cannot add progress note or reassign PIC on closed Selesai case without re-opening -> 409
            assert (
                client.patch(
                    f"/api/v1/dashboard/cases/{case_id}",
                    headers=headers,
                    json={"catatan": "Mencoba update tanpa reopen"},
                ).json()["code"]
                == "INVALID_WORKFLOW_TRANSITION"
            )
            assert (
                client.post(
                    f"/api/v1/dashboard/cases/{case_id}/assign",
                    headers=headers,
                    json={"penanggung_jawab_id": ids["anggota2"]},
                ).json()["code"]
                == "INVALID_WORKFLOW_TRANSITION"
            )

            # Re-open without reason >= 10 chars -> 422 REOPEN_REASON_REQUIRED
            assert (
                client.patch(
                    f"/api/v1/dashboard/cases/{case_id}",
                    headers=headers,
                    json={"status": "Ditindaklanjuti", "catatan": "singkat"},
                ).json()["code"]
                == "REOPEN_REASON_REQUIRED"
            )

            # Valid re-open (`Selesai -> Ditindaklanjuti`) resets selesai_pada & kode_akses_expires_at
            r_reopen = client.patch(
                f"/api/v1/dashboard/cases/{case_id}",
                headers=headers,
                json={
                    "status": "Ditindaklanjuti",
                    "catatan": "Pelapor melaporkan lampu bagian ujung selatan kembali padam setelah hujan.",
                },
            )
            assert r_reopen.status_code == 200, r_reopen.text
            assert r_reopen.json()["item"]["status"] == "Ditindaklanjuti"
            assert r_reopen.json()["item"]["selesai_pada"] is None

            selesai_after, expires_after = isolated_test_db.run_sync(_fetch_expiry)
            assert selesai_after is None and expires_after is None

            # Verify public 2FA tracking still works & sees public timeline entries
            r_track = client.post(
                "/api/v1/public/aspirations/track",
                json={"kode_pelacakan": "ASP-UMS-2026-W44RES01", "kode_akses": raw_code},
            )
            assert r_track.status_code == 200
            assert r_track.json()["item"]["status"] == "Ditindaklanjuti"

            # Verify history endpoint is append-only (no DELETE allowed) and preserves all steps
            r_hist = client.get(f"/api/v1/dashboard/cases/{case_id}/history")
            assert r_hist.status_code == 200
            hist = r_hist.json()
            assert len(hist["riwayat_status"]) >= 5  # initial + promote + escalate + close + reopen
            assert len(hist["riwayat_penugasan"]) == 1
            assert client.delete(f"/api/v1/dashboard/cases/{case_id}/history").status_code == 405
    finally:
        _cleanup_wave44_data(isolated_test_db)


# ===========================================================================
# 6. Privacy Protection on Anonymous Rows & Search Oracle Prevention
# ===========================================================================


def test_wave44_privacy_anonymous_contact_and_search_oracle_protection(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """Verify anonymous identity stripping, restricted voluntary contact, search oracle block, and internal notes."""
    _reset_limiter()
    _cleanup_wave44_data(isolated_test_db)
    ids = _seed_extra_users(isolated_test_db)

    async def _seed_master_for_anon(session: AsyncSession) -> tuple[int, int]:
        async with session.begin():
            fak = Fakultas(kode="FKI-W44", nama="Fakultas Komunikasi dan Informatika W44")
            session.add(fak)
            await session.flush()
            prodi = ProgramStudi(fakultas_id=fak.id, nama="Teknik Informatika W44", jenjang="S1")
            session.add(prodi)
            await session.flush()
            return int(fak.id), int(prodi.id)

    fak_id, prodi_id = isolated_test_db.run_sync(_seed_master_for_anon)
    raw_code = "AnonTrackSecretW44!99"
    anon_email = "l200999888@student.ums.ac.id"
    anon_wa = "081299998888"
    anon_id = _create_aspiration(
        isolated_test_db,
        kode_pelacakan="ASP-UMS-2026-W44ANON1",
        judul="Dugaan pungutan tidak resmi pada layanan administrasi",
        isi="Terdapat permintaan biaya tambahan tanpa kuitansi resmi pada pengurusan berkas.",
        mode_identitas=ModeIdentitas.ANONIM,
        nama_pelapor=None,
        nim_pelapor=None,
        email_pelapor=anon_email,
        whatsapp_pelapor=anon_wa,
        raw_access_code=raw_code,
        fakultas_id=fak_id,
        program_studi_id=prodi_id,
    )
    app = isolated_test_db.create_app()

    try:
        with TestClient(app) as koor_client:
            csrf = _login_and_csrf(
                koor_client,
                settings.SEED_COORDINATOR_EMAIL,
                settings.SEED_COORDINATOR_PASSWORD,
            )
            headers = _csrf_headers(csrf)

            # Promote anonymous aspiration, mark is_publik=True, and assign to anggota1
            r_prom = koor_client.post(
                f"/api/v1/dashboard/aspirations/{anon_id}/promote",
                headers=headers,
                json={"penanggung_jawab_id": ids["anggota1"], "is_publik": True},
            )
            assert r_prom.status_code == 200

            # 1. Search oracle check: searching anonymous NIM from email MUST return 0 items!
            assert (
                koor_client.get(
                    "/api/v1/dashboard/aspirations",
                    params={"search": "l200999888"},
                ).json()["data"]
                == []
            )
            assert (
                koor_client.get(
                    "/api/v1/dashboard/cases",
                    params={"search": "l200999888"},
                ).json()["data"]
                == []
            )

            # 2. List projection hides identity & voluntary contact on anonymous rows
            list_items = koor_client.get("/api/v1/dashboard/aspirations").json()["data"]
            assert len(list_items) == 1
            assert list_items[0]["pelapor"] == {
                "is_anonymous": True,
                "label_pelapor": "Anonim",
                "nama_pelapor": None,
                "nim_pelapor": None,
            }
            assert anon_email not in str(list_items[0])
            assert anon_wa not in str(list_items[0])

            # 3. Detail for koordinator strips identity/faculty/prodi, exposes voluntary contact ONLY in kontak_tindak_lanjut
            det_koor = koor_client.get(f"/api/v1/dashboard/cases/{anon_id}").json()["item"]
            assert det_koor["is_anonymous"] is True
            assert det_koor["fakultas_id"] is None
            assert det_koor["program_studi_id"] is None
            assert det_koor["kontak_tindak_lanjut"] == {
                "is_anonymous": True,
                "nama_pelapor": None,
                "nim_pelapor": None,
                "email_pelapor": anon_email,
                "whatsapp_pelapor": anon_wa,
            }

            # Add an internal-only note (tampil_publik=False)
            assert (
                koor_client.patch(
                    f"/api/v1/dashboard/cases/{anon_id}",
                    headers=headers,
                    json={
                        "catatan": "RAHASIA_INTERNAL_KOMISI_JANGAN_TAMPIL_PUBLIK",
                        "tampil_publik": False,
                    },
                ).status_code
                == 200
            )

        # 4. Assigned PIC anggota1 sees voluntary contact (identity stripped)
        _reset_limiter()
        with TestClient(app) as a1_client:
            _login_and_csrf(
                a1_client,
                settings.SEED_MEMBER_EMAIL,
                settings.SEED_MEMBER_PASSWORD,
            )
            det_a1 = a1_client.get(f"/api/v1/dashboard/cases/{anon_id}").json()["item"]
            assert det_a1["kontak_tindak_lanjut"]["email_pelapor"] == anon_email
            assert det_a1["kontak_tindak_lanjut"]["nama_pelapor"] is None

        # 5. Non-PIC anggota2 denied 403 FORBIDDEN_CASE_OWNER
        _reset_limiter()
        with TestClient(app) as a2_client:
            _login_and_csrf(a2_client, _MEMBER2_EMAIL, _MEMBER2_PASSWORD)
            r_a2 = a2_client.get(f"/api/v1/dashboard/cases/{anon_id}")
            assert r_a2.status_code == 403
            assert r_a2.json()["code"] == "FORBIDDEN_CASE_OWNER"

        # 6. Public 2FA tracking & public feed NEVER expose internal notes or voluntary contact
        _reset_limiter()
        with TestClient(app) as pub_client:
            r_track = pub_client.post(
                "/api/v1/public/aspirations/track",
                json={"kode_pelacakan": "ASP-UMS-2026-W44ANON1", "kode_akses": raw_code},
            )
            assert r_track.status_code == 200
            track_text = r_track.text
            assert "RAHASIA_INTERNAL_KOMISI_JANGAN_TAMPIL_PUBLIK" not in track_text
            assert anon_email not in track_text
            assert anon_wa not in track_text

            r_feed = pub_client.get("/api/v1/public/aspirations")
            assert r_feed.status_code == 200
            assert "RAHASIA_INTERNAL_KOMISI_JANGAN_TAMPIL_PUBLIK" not in r_feed.text
            assert anon_email not in r_feed.text
    finally:
        _cleanup_wave44_data(isolated_test_db)
