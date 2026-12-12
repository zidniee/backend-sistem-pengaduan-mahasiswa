"""Phase 8.2.1 Unit Tujuan Master Data, Historical FK/Snapshot & ML Compatibility Tests.

Covers all 10 technical constraints and regression scenarios on isolated `TestDatabaseContext`.
"""

import asyncio
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Tuple

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.rate_limiter import default_rate_limiter
from app.core.security import hash_password
from app.models import (
    Aspirasi,
    Audiensi,
    Kategori,
    ModeIdentitas,
    Pengguna,
    PeranPengguna,
    PrediksiML,
    RekomendasiIsu,
    RiwayatValidasiKlasifikasi,
    StatusAspirasi,
    StatusVerifikasi,
    UnitTujuan,
    UrgensiAspirasi,
)
from app.modules.classification.ml.constants import CANONICAL_TARGET_UNIT_SPECS
from app.modules.classification.ml.loader import ArtifactLoader, ArtifactPaths
from app.modules.classification.ml.pipeline import ModelRegistry
from app.modules.classification.ml.predictor import PredictionOutcome
from app.modules.classification.models import (
    KeputusanValidasiML,
    StatusInferensiML,
    StatusValidasiML,
)
from app.modules.classification.services.classification_service import ClassificationService
from app.modules.rbac.constants import PermissionCode
from db_guard import TestDatabaseContext

pytestmark = pytest.mark.usefixtures("seeded_test_db")

_SUPER_ADMIN_EMAIL = "tunit.superadmin@dpm.ums.ac.id"
_SUPER_ADMIN_PASS = "SuperAdminTUnit!99"


def _reset_limiter() -> None:
    asyncio.run(default_rate_limiter.reset())


def _login_client(client: TestClient, email: str, password: str) -> str:
    r = client.post(
        "/api/v1/auth/login",
        json={"identifier": email, "password": password},
    )
    assert r.status_code == 200, r.text
    csrf_cookie = client.cookies.get(settings.CSRF_COOKIE_NAME)
    assert csrf_cookie
    return csrf_cookie


def _csrf_headers(csrf_token: str) -> dict[str, str]:
    return {
        settings.CSRF_HEADER_NAME: csrf_token,
        "Origin": "http://localhost:3000",
    }


def _ensure_super_admin(isolated_test_db: TestDatabaseContext) -> int:
    async def _op(session: AsyncSession) -> int:
        async with session.begin():
            existing = (
                await session.execute(select(Pengguna).where(Pengguna.email == _SUPER_ADMIN_EMAIL))
            ).scalar_one_or_none()
            if existing is not None:
                existing.peran = PeranPengguna.SUPER_ADMIN
                existing.status_aktif = True
                existing.deleted_at = None
                return int(existing.id)
            row = Pengguna(
                nama="Super Admin Uji Unit Tujuan",
                email=_SUPER_ADMIN_EMAIL,
                kata_sandi=hash_password(_SUPER_ADMIN_PASS),
                peran=PeranPengguna.SUPER_ADMIN,
                nomor_induk="SATU0001",
                status_aktif=True,
            )
            session.add(row)
            await session.flush()
            return int(row.id)

    return isolated_test_db.run_sync(_op)


class _StubRegistry(ModelRegistry):
    """Minimal registry stub returning controlled discrete ML predictions."""

    def __init__(self, outcome: PredictionOutcome) -> None:
        super().__init__()
        self._fixed_outcome = outcome

    def predict(self, judul, isi) -> PredictionOutcome:
        return self._fixed_outcome


def test_ml_artifact_estimator_classes_match_13_seeded_target_units(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """1. Verify `pipeline_aspirasi_ums.joblib` Estimator[2] 13 classes match seeded `unit_tujuan`."""
    paths = ArtifactPaths.from_settings()
    if not paths.pipeline_path.is_file():
        pytest.skip(f"ML pipeline artifact absent at {paths.pipeline_path}")

    report = ArtifactLoader.load(paths)
    assert report.bundle is not None
    artifact_classes = tuple(str(c) for c in report.bundle.target_unit_classes)
    assert len(artifact_classes) == 13
    assert set(artifact_classes) == {nama for _kode, nama in CANONICAL_TARGET_UNIT_SPECS}

    async def _fetch_seeded(session: AsyncSession) -> dict[str, Tuple[str, str, str | None]]:
        rows = (await session.execute(select(UnitTujuan))).scalars().all()
        return {row.kode: (row.nama, row.ml_class_label or "", row.ml_class_label) for row in rows}

    seeded = isolated_test_db.run_sync(_fetch_seeded)
    assert len(seeded) >= 13
    seeded_ml_labels = {val[2] for val in seeded.values() if val[2] is not None}
    assert seeded_ml_labels == set(artifact_classes)


@pytest.mark.integration
def test_target_unit_rbac_crud_code_lock_and_non_reuse_uniqueness(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """2, 9 & 10. Verify permission isolation, code lock, non-reuse uniqueness, and soft-delete."""
    from app.main import app

    _ensure_super_admin(isolated_test_db)
    _reset_limiter()

    with TestClient(app) as client:
        # Non-authorized roles -> 403
        for email, pwd in (
            (settings.SEED_MEMBER_EMAIL, settings.SEED_MEMBER_PASSWORD),
            (settings.SEED_STUDENT_EMAIL, settings.SEED_STUDENT_PASSWORD),
            (_SUPER_ADMIN_EMAIL, _SUPER_ADMIN_PASS),
        ):
            user_csrf = _login_client(client, email, pwd)
            r_forb = client.get("/api/v1/admin/meta/target-units")
            assert r_forb.status_code == 403
            r_out = client.post("/api/v1/auth/logout", headers=_csrf_headers(user_csrf))
            assert r_out.status_code == 200

        # Koordinator (`master.unit_tujuan.manage`) -> full CRUD
        csrf = _login_client(client, settings.SEED_COORDINATOR_EMAIL, settings.SEED_COORDINATOR_PASSWORD)
        headers = _csrf_headers(csrf)

        r_list = client.get("/api/v1/admin/meta/target-units?limit=20")
        assert r_list.status_code == 200
        list_body = r_list.json()
        assert list_body["meta"]["total_items"] == 13
        keuangan = next(x for x in list_body["data"] if x["kode"] == "DIR_KEUANGAN")
        assert keuangan["ml_class_label"] == "Direktorat Keuangan"
        assert keuangan["is_ml_canonical"] is True

        # Canonical ML unit code cannot be altered -> 409 TARGET_UNIT_CODE_LOCKED
        r_lock = client.patch(
            f"/api/v1/admin/meta/target-units/{keuangan['id']}",
            json={"kode": "DIR_KEUANGAN_BARU"},
            headers=headers,
        )
        assert r_lock.status_code == 409
        assert r_lock.json()["code"] == "TARGET_UNIT_CODE_LOCKED"

        # Create custom unit -> ml_class_label MUST stay NULL
        r_create = client.post(
            "/api/v1/admin/meta/target-units",
            json={
                "kode": "BIRO_HUKUM_UMS",
                "nama": "Biro Hukum dan Etika Akademik",
                "deskripsi": "Unit uji non-kanonis baru",
            },
            headers=headers,
        )
        assert r_create.status_code == 201, r_create.text
        created = r_create.json()["item"]
        assert created["kode"] == "BIRO_HUKUM_UMS"
        assert created["ml_class_label"] is None
        assert created["is_ml_canonical"] is False

        # Reject ml_class_label injection via extra="forbid"
        r_inject = client.post(
            "/api/v1/admin/meta/target-units",
            json={"kode": "TEST_INJ", "nama": "Test Inj", "ml_class_label": "Direktorat Keuangan"},
            headers=headers,
        )
        assert r_inject.status_code == 422

        # Soft-delete unreferenced custom unit -> 200
        r_del = client.delete(f"/api/v1/admin/meta/target-units/{created['id']}", headers=headers)
        assert r_del.status_code == 200
        assert r_del.json()["item"]["deleted_at"] is not None

        # Strict non-reuse: reusing soft-deleted kode or nama -> 409
        r_dup_code = client.post(
            "/api/v1/admin/meta/target-units",
            json={"kode": "BIRO_HUKUM_UMS", "nama": "Nama Lain Unik"},
            headers=headers,
        )
        assert r_dup_code.status_code == 409
        assert r_dup_code.json()["code"] == "TARGET_UNIT_CODE_ALREADY_EXISTS"

        r_dup_name = client.post(
            "/api/v1/admin/meta/target-units",
            json={"kode": "KODE_UNIK_BARU", "nama": "Biro Hukum dan Etika Akademik"},
            headers=headers,
        )
        assert r_dup_name.status_code == 409
        assert r_dup_name.json()["code"] == "TARGET_UNIT_NAME_ALREADY_EXISTS"


@pytest.mark.integration
def test_ml_resolution_unresolved_labels_and_new_unit_never_becomes_ml_class(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """6, 7 & HITL Audit. Unknown/inactive ML labels preserve raw prediction & reject APPROVED."""
    from app.main import app

    _reset_limiter()

    async def _setup(session: AsyncSession) -> Tuple[int, int]:
        async with session.begin():
            cat = (
                await session.execute(select(Kategori).where(Kategori.is_active.is_(True)).limit(1))
            ).scalar_one()
            admin_unit = UnitTujuan(
                kode="UNIT_BARU_NON_ML",
                nama="Satgas Disiplin Kampus Baru",
                ml_class_label=None,
                is_active=True,
            )
            session.add(admin_unit)
            asp = Aspirasi(
                kode_pelacakan="ASP-TUNIT-ML-01",
                judul="Uji Resolusi ML Unit Tujuan",
                isi="Narasi lengkap uji klasifikasi Linear SVM dengan unit tidak terpetakan.",
                mode_identitas=ModeIdentitas.ANONIM,
                status_verifikasi=StatusVerifikasi.MENUNGGU_VERIFIKASI,
                status=StatusAspirasi.DITERIMA,
                urgensi=UrgensiAspirasi.SEDANG,
            )
            session.add(asp)
            await session.flush()
            return int(cat.id), int(asp.id)

    cat_id, asp_id = isolated_test_db.run_sync(_setup)

    # 1. Prediction matching ONLY an admin unit with ml_class_label=NULL MUST remain unresolved
    async def _run_pred_new_unit_name(session: AsyncSession):
        stub = _StubRegistry(
            PredictionOutcome(
                status_inferensi=StatusInferensiML.BERHASIL,
                kategori_label=None,
                urgensi=UrgensiAspirasi.TINGGI,
                unit_tujuan="Satgas Disiplin Kampus Baru",
                prob_unit_tujuan=0.8123,
                model_version="v-test-ml",
            )
        )
        return await ClassificationService.classify_after_submit(
            session,
            aspiration_id=asp_id,
            judul="Uji Resolusi ML",
            isi="Isi uji resolusi",
            registry=stub,
        )

    pred_unmapped = isolated_test_db.run_sync(_run_pred_new_unit_name)
    assert pred_unmapped.prediksi_unit_tujuan == "Satgas Disiplin Kampus Baru"
    assert pred_unmapped.prediksi_unit_tujuan_id is None
    assert pred_unmapped.prob_unit_tujuan == pytest.approx(0.8123)
    assert "TARGET_UNIT_LABEL_UNRESOLVED" in (pred_unmapped.pesan_error_ringkas or "")

    # 2. Deactivated canonical unit (`DIR_KEUANGAN`) -> ML prediction records TARGET_UNIT_INACTIVE
    async def _deactivate_and_predict(session: AsyncSession):
        async with session.begin():
            u = (
                await session.execute(select(UnitTujuan).where(UnitTujuan.kode == "DIR_KEUANGAN"))
            ).scalar_one()
            u.is_active = False

        stub = _StubRegistry(
            PredictionOutcome(
                status_inferensi=StatusInferensiML.BERHASIL,
                kategori_label=None,
                urgensi=UrgensiAspirasi.TINGGI,
                unit_tujuan="Direktorat Keuangan",
                prob_unit_tujuan=0.9001,
                model_version="v-test-inactive",
            )
        )
        pred_cat = (
            await session.execute(select(Kategori).where(Kategori.id == cat_id))
        ).scalar_one()
        stub._fixed_outcome = PredictionOutcome(
            status_inferensi=StatusInferensiML.BERHASIL,
            kategori_label=pred_cat.nama,
            urgensi=UrgensiAspirasi.TINGGI,
            unit_tujuan="Direktorat Keuangan",
            prob_kategori=0.88,
            prob_urgensi=0.77,
            prob_unit_tujuan=0.9001,
            model_version="v-test-inactive",
        )
        return await ClassificationService.classify_after_submit(
            session,
            aspiration_id=asp_id,
            judul="Uji Inactive Unit",
            isi="Isi uji inactive",
            registry=stub,
        )

    pred_inactive = isolated_test_db.run_sync(_deactivate_and_predict)
    assert pred_inactive.prediksi_unit_tujuan == "Direktorat Keuangan"
    assert pred_inactive.prediksi_unit_tujuan_id is None
    assert pred_inactive.prob_unit_tujuan == pytest.approx(0.9001)
    assert "TARGET_UNIT_INACTIVE" in (pred_inactive.pesan_error_ringkas or "")

    with TestClient(app) as client:
        csrf = _login_client(client, settings.SEED_COORDINATOR_EMAIL, settings.SEED_COORDINATOR_PASSWORD)
        headers = _csrf_headers(csrf)

        # HITL APPROVED rejected with 409 because unit is inactive/unresolved
        r_app = client.post(
            f"/api/v1/dashboard/aspirations/{asp_id}/classification/validate",
            json={"keputusan": "approved"},
            headers=headers,
        )
        assert r_app.status_code == 409
        assert r_app.json()["code"] == "PREDICTED_TARGET_UNIT_INACTIVE"

        # HITL CORRECTED to active admin-created unit succeeds & preserves original raw ML output
        r_corr = client.post(
            f"/api/v1/dashboard/aspirations/{asp_id}/classification/validate",
            json={
                "keputusan": "corrected",
                "final_kategori_id": cat_id,
                "final_urgensi": "Tinggi",
                "final_unit_tujuan": "Satgas Disiplin Kampus Baru",
                "catatan": "Koreksi manual ke unit aktif baru.",
            },
            headers=headers,
        )
        assert r_corr.status_code == 200, r_corr.text
        body = r_corr.json()
        assert body["current_classification"]["unit_tujuan"] == "Satgas Disiplin Kampus Baru"
        assert body["current_classification"]["unit_tujuan_id"] is not None
        assert body["prediksi_ml_terbaru"]["prediksi_unit_tujuan"] == "Direktorat Keuangan"
        assert body["prediksi_ml_terbaru"]["prob_unit_tujuan"] == pytest.approx(0.9001)
        assert body["validation"]["awal_unit_tujuan"] == "Direktorat Keuangan"
        assert body["validation"]["final_unit_tujuan"] == "Satgas Disiplin Kampus Baru"

    # Restore DIR_KEUANGAN active state and clean up isolated test rows
    async def _restore_state(session: AsyncSession) -> None:
        async with session.begin():
            u = (
                await session.execute(select(UnitTujuan).where(UnitTujuan.kode == "DIR_KEUANGAN"))
            ).scalar_one()
            u.is_active = True
            await session.execute(delete(RiwayatValidasiKlasifikasi).where(RiwayatValidasiKlasifikasi.aspirasi_id == asp_id))
            await session.execute(delete(PrediksiML).where(PrediksiML.aspirasi_id == asp_id))
            await session.execute(delete(Aspirasi).where(Aspirasi.id == asp_id))
            await session.execute(delete(UnitTujuan).where(UnitTujuan.kode == "UNIT_BARU_NON_ML"))

    isolated_test_db.run_sync(_restore_state)


@pytest.mark.integration
def test_rename_preserves_historical_snapshots_groups_by_fk_and_blocks_delete(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """3, 4, 5, 8 & Reference Integrity Across Workflow, Advocacy, Dashboard & Reports."""
    from app.main import app

    _reset_limiter()

    async def _seed_cat_id(session: AsyncSession) -> int:
        cat = (
            await session.execute(select(Kategori).where(Kategori.is_active.is_(True)).limit(1))
        ).scalar_one()
        return int(cat.id)

    cat_id = isolated_test_db.run_sync(_seed_cat_id)

    with TestClient(app) as client:
        csrf = _login_client(client, settings.SEED_COORDINATOR_EMAIL, settings.SEED_COORDINATOR_PASSWORD)
        headers = _csrf_headers(csrf)

        # Lookup unit DIR_KEUANGAN
        r_units = client.get("/api/v1/admin/meta/target-units?search=DIR_KEUANGAN")
        keuangan = r_units.json()["data"][0]
        unit_id = keuangan["id"]

        # Create manual aspiration BEFORE rename -> snapshot = "Direktorat Keuangan"
        r_asp1 = client.post(
            "/api/v1/dashboard/aspirations",
            json={
                "judul": "Keluhan UKT Sebelum Rename",
                "isi": "Uji snapshot sebelum nama unit diubah oleh koordinator.",
                "is_anonymous": False,
                "nama_pelapor": "Budi Uji",
                "nim_pelapor": "L200230001",
                "email_pelapor": "l200230001@student.ums.ac.id",
                "whatsapp_pelapor": "081234567890",
                "kategori_id": cat_id,
                "urgensi": "Tinggi",
                "unit_tujuan": "Direktorat Keuangan",
                "status_verifikasi": "diterima",
            },
            headers=headers,
        )
        assert r_asp1.status_code == 201, r_asp1.text
        asp1_id = r_asp1.json()["item"]["id"]

        # Create audience & issue BEFORE rename -> both store FK + snapshot
        r_aud = client.post(
            "/api/v1/dashboard/audiences",
            json={
                "judul": "Audiensi UKT Sebelum Rename",
                "tanggal": date.today().isoformat(),
                "unit_tujuan": "Direktorat Keuangan",
                "aspirasi_ids": [asp1_id],
            },
            headers=headers,
        )
        assert r_aud.status_code == 201, r_aud.text

        r_iss = client.post(
            "/api/v1/dashboard/issues",
            json={
                "judul": "Kajian Biaya Pendidikan UMS",
                "kategori_id": cat_id,
                "cakupan_kampus": "Seluruh Fakultas",
                "unit_tujuan": "Direktorat Keuangan",
                "urgensi": "Tinggi",
                "isi_rekomendasi": "Evaluasi menyeluruh skema pembayaran dan cicilan UKT mahasiswa.",
            },
            headers=headers,
        )
        assert r_iss.status_code == 201, r_iss.text

        # Rename master unit (`Direktorat Keuangan` -> `Direktorat Keuangan & Aset Finansial`)
        new_name = "Direktorat Keuangan & Aset Finansial"
        r_ren = client.patch(
            f"/api/v1/admin/meta/target-units/{unit_id}",
            json={"nama": new_name},
            headers=headers,
        )
        assert r_ren.status_code == 200, r_ren.text
        renamed_item = r_ren.json()["item"]
        assert renamed_item["nama"] == new_name
        assert renamed_item["ml_class_label"] == "Direktorat Keuangan"

        # Verify historical snapshot on asp1 was NOT mass-updated
        r_det1 = client.get(f"/api/v1/dashboard/aspirations/{asp1_id}")
        assert r_det1.status_code == 200
        assert r_det1.json()["item"]["unit_tujuan"] == "Direktorat Keuangan"

        # Create second aspiration AFTER rename -> snapshot = new_name, same unit_tujuan_id
        r_asp2 = client.post(
            "/api/v1/dashboard/aspirations",
            json={
                "judul": "Keluhan UKT Sesudah Rename",
                "isi": "Uji konsistensi FK unit_tujuan_id lintas perubahan nama unit.",
                "is_anonymous": True,
                "kategori_id": cat_id,
                "urgensi": "Tinggi",
                "unit_tujuan": new_name,
                "status_verifikasi": "diterima",
            },
            headers=headers,
        )
        assert r_asp2.status_code == 201, r_asp2.text
        asp2_id = r_asp2.json()["item"]["id"]

        # Verify DB FK consistency on asp1, asp2, audiensi, rekomendasi_isu
        async def _verify_db_links(session: AsyncSession) -> None:
            a1 = (await session.execute(select(Aspirasi).where(Aspirasi.id == asp1_id))).scalar_one()
            a2 = (await session.execute(select(Aspirasi).where(Aspirasi.id == asp2_id))).scalar_one()
            assert a1.unit_tujuan_id == unit_id and a1.unit_tujuan == "Direktorat Keuangan"
            assert a2.unit_tujuan_id == unit_id and a2.unit_tujuan == new_name
            au = (await session.execute(select(Audiensi))).scalar_one()
            assert au.unit_tujuan_id == unit_id and au.unit_tujuan == "Direktorat Keuangan"
            rec = (await session.execute(select(RekomendasiIsu))).scalar_one()
            assert rec.unit_tujuan_id == unit_id and rec.unit_tujuan == "Direktorat Keuangan"

        isolated_test_db.run_sync(_verify_db_links)

        # Dashboard summary groups BOTH asp1 and asp2 into ONE bucket under new_name via FK
        r_sum = client.get("/api/v1/dashboard/summary")
        assert r_sum.status_code == 200
        unit_dists = r_sum.json()["distribusi_unit_tujuan"]
        matched_bucket = [d for d in unit_dists if d["unit_tujuan"] == new_name]
        assert len(matched_bucket) == 1
        assert matched_bucket[0]["jumlah_aspirasi"] == 2
        assert all(d["unit_tujuan"] != "Direktorat Keuangan" for d in unit_dists)

        # Reports preview pemetaan-isu groups BOTH asp1 & asp2 into ONE row via FK
        r_rep = client.get("/api/v1/dashboard/reports/pemetaan-isu/preview")
        assert r_rep.status_code == 200
        rep_body = r_rep.json()
        unit_chart = next(ch for ch in rep_body["charts"] if ch["key"] == "issue_by_target_unit")
        assert any(pt["label"] == new_name and pt["total"] == 2 for pt in unit_chart["data"])
        assert all(pt["label"] != "Direktorat Keuangan" for pt in unit_chart["data"])
        table_rows = rep_body["table"]["data"]
        assert any(row["unit_tujuan"] == new_name and row["jumlah_aspirasi"] == 2 for row in table_rows)

        # Internal dropdown reflects renamed active unit immediately
        r_meta = client.get("/api/v1/dashboard/meta/target-units")
        assert r_meta.status_code == 200
        meta_names = [item["nama"] for item in r_meta.json()["target_units"]]
        assert new_name in meta_names
        assert "Direktorat Keuangan" not in meta_names

        # Referenced unit cannot be deleted -> 409 MASTER_DATA_IN_USE
        r_del_ref = client.delete(f"/api/v1/admin/meta/target-units/{unit_id}", headers=headers)
        assert r_del_ref.status_code == 409
        assert r_del_ref.json()["code"] == "MASTER_DATA_IN_USE"

        # Deactivate unit via PATCH -> removed from /dashboard/meta/target-units & rejected for new writes,
        # while historical detail and summary remain readable!
        r_deact = client.patch(
            f"/api/v1/admin/meta/target-units/{unit_id}",
            json={"is_active": False},
            headers=headers,
        )
        assert r_deact.status_code == 200
        assert r_deact.json()["item"]["is_active"] is False

        r_meta_after = client.get("/api/v1/dashboard/meta/target-units")
        assert all(item["kode"] != "DIR_KEUANGAN" for item in r_meta_after.json()["target_units"])
        assert len(r_meta_after.json()["target_units"]) == 12

        r_new_rejected = client.post(
            "/api/v1/dashboard/audiences",
            json={
                "judul": "Audiensi Ditolak Unit Nonaktif",
                "tanggal": date.today().isoformat(),
                "unit_tujuan": new_name,
            },
            headers=headers,
        )
        assert r_new_rejected.status_code == 400
        assert r_new_rejected.json()["code"] == "INVALID_TARGET_UNIT"

        # Historical snapshot still readable after deactivation
        r_hist_det = client.get(f"/api/v1/dashboard/aspirations/{asp1_id}")
        assert r_hist_det.status_code == 200
        assert r_hist_det.json()["item"]["unit_tujuan"] == "Direktorat Keuangan"

        # Filtering dashboard by inactive historical unit still works
        r_hist_sum = client.get("/api/v1/dashboard/summary", params={"unit_tujuan": new_name})
        assert r_hist_sum.status_code == 200
        assert r_hist_sum.json()["ringkasan_aspirasi"]["total_aspirasi"] == 2


@pytest.mark.integration
def test_internal_target_units_read_rbac_matrix_and_isolation(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """AUD-82-01. Enforce strict RBAC on GET /api/v1/dashboard/meta/target-units (401/403/200)."""
    from app.main import app
    from app.models import Permission, Role, RolePermission

    _ensure_super_admin(isolated_test_db)
    _reset_limiter()

    def _set_unit_active(is_active: bool) -> None:
        async def _op(session: AsyncSession) -> None:
            async with session.begin():
                row = (
                    await session.execute(
                        select(UnitTujuan).where(UnitTujuan.kode == "DIR_KEUANGAN")
                    )
                ).scalar_one()
                row.is_active = is_active

        isolated_test_db.run_sync(_op)

    # Restore canonical active state cleanly in case prior test in module left DIR_KEUANGAN inactive
    _set_unit_active(True)

    def _toggle_member_permission(perm_code: str, grant: bool) -> bool:
        async def _op(session: AsyncSession) -> bool:
            async with session.begin():
                role_row = (
                    await session.execute(select(Role).where(Role.kode == "anggota"))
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
                if grant and existing is None:
                    session.add(RolePermission(role_id=role_row.id, permission_id=perm_row.id))
                    return True
                if not grant and existing is not None:
                    await session.delete(existing)
                    return True
                return False

        return isolated_test_db.run_sync(_op)

    relevant_read_permissions = (
        PermissionCode.ASPIRATION_VIEW.value,
        PermissionCode.ASPIRATION_ASSIGN.value,
        PermissionCode.CLASSIFICATION_VALIDATE.value,
        PermissionCode.DASHBOARD_VIEW.value,
        PermissionCode.ADVOCACY_MANAGE.value,
        PermissionCode.REPORT_EXPORT.value,
        PermissionCode.MASTER_UNIT_TUJUAN_MANAGE.value,
    )

    with TestClient(app) as client:
        # 1. Public unauthenticated path removed (404); internal path unauthenticated -> 401
        assert client.get("/api/v1/meta/target-units").status_code == 404
        r_anon = client.get("/api/v1/dashboard/meta/target-units")
        assert r_anon.status_code == 401
        assert r_anon.json()["code"] == "UNAUTHENTICATED"

        # 2. Mahasiswa, Super Admin, and default Anggota (case.view_own/aspiration.update) -> 403
        for email, pwd in (
            (settings.SEED_STUDENT_EMAIL, settings.SEED_STUDENT_PASSWORD),
            (_SUPER_ADMIN_EMAIL, _SUPER_ADMIN_PASS),
            (settings.SEED_MEMBER_EMAIL, settings.SEED_MEMBER_PASSWORD),
        ):
            csrf = _login_client(client, email, pwd)
            r_forb = client.get("/api/v1/dashboard/meta/target-units")
            assert r_forb.status_code == 403, f"Expected 403 for {email}, got {r_forb.status_code}"
            assert r_forb.json()["code"] == "FORBIDDEN_PERMISSION"
            assert client.post("/api/v1/auth/logout", headers=_csrf_headers(csrf)).status_code == 200

        # 3. Koordinator -> 200 with minimal fields (id, kode, nama, deskripsi), zero ml_class_label
        csrf_koor = _login_client(
            client,
            settings.SEED_COORDINATOR_EMAIL,
            settings.SEED_COORDINATOR_PASSWORD,
        )
        r_koor = client.get("/api/v1/dashboard/meta/target-units")
        assert r_koor.status_code == 200
        koor_units = r_koor.json()["target_units"]
        assert len(koor_units) >= 13
        for item in koor_units:
            assert set(item.keys()) == {"id", "kode", "nama", "deskripsi"}
            assert "ml_class_label" not in item
        assert client.post("/api/v1/auth/logout", headers=_csrf_headers(csrf_koor)).status_code == 200

        # 4. Anggota dynamically granted EACH relevant read permission in live DB -> 200;
        #    CRUD endpoint remains strictly locked to master.unit_tujuan.manage (403 for other 6 perms).
        for perm_code in relevant_read_permissions:
            added = _toggle_member_permission(perm_code, True)
            try:
                csrf_m = _login_client(
                    client,
                    settings.SEED_MEMBER_EMAIL,
                    settings.SEED_MEMBER_PASSWORD,
                )
                r_allowed = client.get("/api/v1/dashboard/meta/target-units")
                assert r_allowed.status_code == 200, (
                    f"Expected 200 for anggota with dynamic {perm_code}, got {r_allowed.status_code}"
                )
                assert len(r_allowed.json()["target_units"]) >= 13

                r_admin = client.get("/api/v1/admin/meta/target-units")
                if perm_code == PermissionCode.MASTER_UNIT_TUJUAN_MANAGE.value:
                    assert r_admin.status_code == 200
                else:
                    assert r_admin.status_code == 403

                assert client.post("/api/v1/auth/logout", headers=_csrf_headers(csrf_m)).status_code == 200
            finally:
                if added:
                    _toggle_member_permission(perm_code, False)
