"""API layer tests for `app.modules.classification.api` (router, schemas, RBAC, CSRF)."""

import asyncio

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.rate_limiter import default_rate_limiter
from app.models import Aspirasi, PrediksiML, RiwayatValidasiKlasifikasi
from db_guard import TestDatabaseContext

pytestmark = pytest.mark.usefixtures("seeded_test_db")


def _reset_limiter() -> None:
    asyncio.run(default_rate_limiter.reset())


@pytest.mark.integration
def test_classification_api_routes_auth_rbac_and_validation(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """Verify classification endpoints enforce authentication, RBAC, CSRF, and strict schema validation."""
    _reset_limiter()

    async def _seed_asp(session: AsyncSession) -> int:
        async with session.begin():
            asp = Aspirasi(
                kode_pelacakan="ASP-API-CLS-01",
                judul="Uji endpoint API klasifikasi modular",
                isi="Pengujian kontrak API router klasifikasi dan validasi skema Pydantic.",
            )
            session.add(asp)
            await session.flush()
            return int(asp.id)

    async def _cleanup(session: AsyncSession) -> None:
        async with session.begin():
            await session.execute(delete(RiwayatValidasiKlasifikasi))
            await session.execute(delete(PrediksiML))
            await session.execute(delete(Aspirasi))

    asp_id = isolated_test_db.run_sync(_seed_asp)
    app = isolated_test_db.create_app()

    try:
        with TestClient(app) as client:
            # 1. Unauthenticated -> 401
            assert client.get(f"/api/v1/dashboard/aspirations/{asp_id}/classification").status_code == 401

            # 2. Mahasiswa -> 403 FORBIDDEN_PERMISSION
            r_mhs = client.post(
                "/api/v1/auth/login",
                json={
                    "identifier": settings.SEED_STUDENT_EMAIL,
                    "password": settings.SEED_STUDENT_PASSWORD,
                },
            )
            assert r_mhs.status_code == 200
            r_forbidden = client.get(f"/api/v1/dashboard/aspirations/{asp_id}/classification")
            assert r_forbidden.status_code == 403
            assert r_forbidden.json()["code"] == "FORBIDDEN_PERMISSION"

            # 3. Koordinator -> 200 overview & 422 extra field validation
            client.cookies.clear()
            r_koor = client.post(
                "/api/v1/auth/login",
                json={
                    "identifier": settings.SEED_COORDINATOR_EMAIL,
                    "password": settings.SEED_COORDINATOR_PASSWORD,
                },
            )
            assert r_koor.status_code == 200
            csrf = client.cookies.get(settings.CSRF_COOKIE_NAME)
            assert csrf

            r_get = client.get(f"/api/v1/dashboard/aspirations/{asp_id}/classification")
            assert r_get.status_code == 200
            assert r_get.json()["model_readiness"]["state"] == "ready"

            r_extra = client.post(
                f"/api/v1/dashboard/aspirations/{asp_id}/classification/validate",
                headers={settings.CSRF_HEADER_NAME: csrf, "Origin": "http://localhost:3000"},
                json={"keputusan": "approved", "unknown_field": 123},
            )
            assert r_extra.status_code == 422
            assert r_extra.json()["code"] == "VALIDATION_ERROR"
    finally:
        isolated_test_db.run_sync(_cleanup)
