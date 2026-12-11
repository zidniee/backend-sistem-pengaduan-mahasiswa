"""Tests for Phase 2.1 — Metadata & Categories (`GET /api/v1/meta/categories`)."""

import asyncio
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import delete, select
from sqlalchemy.exc import OperationalError

from app.core.rate_limiter import default_rate_limiter
from app.main import create_app
from app.models.seed import DEFAULT_CATEGORIES
from app.modules.aspirations.models import Kategori
from app.modules.aspirations.repository import CategoryRepository
from db_guard import TestDatabaseContext

BACKEND_ROOT = Path(__file__).resolve().parent.parent


def _reset_limiter_sync() -> None:
    asyncio.run(default_rate_limiter.reset())


@pytest.mark.unit
def test_aspirations_module_imports_cleanly_and_registers_openapi() -> None:
    """Aspirations module submodules must import standalone without circular imports and expose OpenAPI."""
    import_checks = [
        "from app.modules.aspirations import aspirations_router, meta_router, CategoryService, CategoryRepository, Kategori",
        "from app.modules.aspirations.models import Kategori, Aspirasi",
        "from app.modules.aspirations.schemas import CategoryResponse, CategoryListResponse",
        "from app.modules.aspirations.repository import CategoryRepository",
        "from app.modules.aspirations.service import CategoryService",
        "from app.modules.aspirations.router import router, meta_router",
        (
            "from app.main import app; "
            "spec = app.openapi(); "
            "assert '/api/v1/meta/categories' in spec['paths']; "
            "assert list(spec['paths']['/api/v1/meta/categories'].keys()) == ['get']"
        ),
    ]
    for stmt in import_checks:
        proc = subprocess.run(
            [sys.executable, "-c", stmt],
            cwd=str(BACKEND_ROOT),
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, f"Standalone import check failed for {stmt!r}:\n{proc.stderr}"

    spec = create_app().openapi()
    get_op = spec["paths"]["/api/v1/meta/categories"]["get"]
    assert "Metadata" in get_op.get("tags", [])
    assert not get_op.get("security")
    response_200 = get_op["responses"]["200"]["content"]["application/json"]["schema"]
    assert response_200["$ref"].endswith("/CategoryListResponse")


@pytest.mark.integration
def test_meta_categories_returns_active_seeded_categories_in_stable_order(
    seeded_test_db: TestDatabaseContext,
) -> None:
    """GET /api/v1/meta/categories must return all active seeded DB rows ordered by ID with strict fields."""
    _reset_limiter_sync()
    app = seeded_test_db.create_app()

    async def _fetch_expected():
        async with seeded_test_db.session_factory() as session:
            rows = (
                await session.execute(
                    select(Kategori)
                    .where(Kategori.is_active.is_(True), Kategori.deleted_at.is_(None))
                    .order_by(Kategori.id.asc())
                )
            ).scalars().all()
            return [
                {
                    "id": row.id,
                    "nama": row.nama,
                    "deskripsi": row.deskripsi,
                    "target_sla_hari": row.target_sla_hari,
                }
                for row in rows
            ]

    expected = asyncio.run(_fetch_expected())
    assert len(expected) == len(DEFAULT_CATEGORIES) == 9

    with TestClient(app) as client:
        res = client.get("/api/v1/meta/categories")

    assert res.status_code == 200
    assert res.headers["content-type"].startswith("application/json")
    body = res.json()
    assert list(body.keys()) == ["categories"]
    assert body["categories"] == expected

    returned_ids = [item["id"] for item in body["categories"]]
    assert returned_ids == sorted(returned_ids)
    for item in body["categories"]:
        assert set(item.keys()) == {"id", "nama", "deskripsi", "target_sla_hari"}
        assert isinstance(item["id"], int) and item["id"] >= 1
        assert isinstance(item["nama"], str) and item["nama"]
        assert isinstance(item["target_sla_hari"], int) and item["target_sla_hari"] >= 1
        assert "deleted_at" not in item
        assert "is_active" not in item
        assert "created_at" not in item
        assert "updated_at" not in item


@pytest.mark.integration
def test_meta_categories_excludes_inactive_and_soft_deleted_records(
    seeded_test_db: TestDatabaseContext,
) -> None:
    """Inactive and soft-deleted categories must never appear in GET /api/v1/meta/categories."""
    _reset_limiter_sync()
    temp_names = (
        "__test_inactive_only__",
        "__test_soft_deleted_only__",
        "__test_inactive_and_deleted__",
        "__test_extra_active__",
    )

    async def _insert_temp_rows() -> None:
        now = datetime.now(timezone.utc)
        async with seeded_test_db.session_factory() as session:
            async with session.begin():
                session.add_all(
                    [
                        Kategori(
                            nama="__test_inactive_only__",
                            deskripsi="Kategori nonaktif untuk pengujian.",
                            target_sla_hari=4,
                            is_active=False,
                            deleted_at=None,
                        ),
                        Kategori(
                            nama="__test_soft_deleted_only__",
                            deskripsi="Kategori soft-deleted meski aktif.",
                            target_sla_hari=4,
                            is_active=True,
                            deleted_at=now,
                        ),
                        Kategori(
                            nama="__test_inactive_and_deleted__",
                            deskripsi="Kategori nonaktif dan soft-deleted.",
                            target_sla_hari=4,
                            is_active=False,
                            deleted_at=now,
                        ),
                        Kategori(
                            nama="__test_extra_active__",
                            deskripsi="Kategori aktif tambahan sementara.",
                            target_sla_hari=6,
                            is_active=True,
                            deleted_at=None,
                        ),
                    ]
                )

    async def _cleanup_temp_rows() -> None:
        async with seeded_test_db.session_factory() as session:
            async with session.begin():
                await session.execute(delete(Kategori).where(Kategori.nama.in_(temp_names)))

    asyncio.run(_insert_temp_rows())
    try:
        app = seeded_test_db.create_app()
        with TestClient(app) as client:
            res = client.get("/api/v1/meta/categories")

        assert res.status_code == 200
        categories = res.json()["categories"]
        returned_names = [item["nama"] for item in categories]
        assert len(categories) == 10
        assert "__test_extra_active__" in returned_names
        assert "__test_inactive_only__" not in returned_names
        assert "__test_soft_deleted_only__" not in returned_names
        assert "__test_inactive_and_deleted__" not in returned_names
    finally:
        asyncio.run(_cleanup_temp_rows())


@pytest.mark.integration
def test_meta_categories_returns_empty_list_when_no_active_categories(
    unseeded_test_db: TestDatabaseContext,
) -> None:
    """When DB has zero active non-deleted categories, endpoint must return HTTP 200 with empty list."""
    _reset_limiter_sync()
    app = unseeded_test_db.create_app()

    with TestClient(app) as client:
        r_empty = client.get("/api/v1/meta/categories")
    assert r_empty.status_code == 200
    assert r_empty.json() == {"categories": []}

    # Even when table is populated exclusively with inactive or soft-deleted records, result stays empty
    async def _insert_hidden_only() -> None:
        now = datetime.now(timezone.utc)
        async with unseeded_test_db.session_factory() as session:
            async with session.begin():
                session.add_all(
                    [
                        Kategori(
                            nama="Hidden Inactive",
                            deskripsi=None,
                            target_sla_hari=7,
                            is_active=False,
                            deleted_at=None,
                        ),
                        Kategori(
                            nama="Hidden Deleted",
                            deskripsi="Sudah dihapus",
                            target_sla_hari=3,
                            is_active=True,
                            deleted_at=now,
                        ),
                    ]
                )

    asyncio.run(_insert_hidden_only())
    with TestClient(app) as client:
        r_hidden = client.get("/api/v1/meta/categories")
    assert r_hidden.status_code == 200
    assert r_hidden.json() == {"categories": []}


@pytest.mark.integration
def test_meta_categories_public_access_headers_cors_and_method_guard(
    seeded_test_db: TestDatabaseContext,
) -> None:
    """Verify public access, standard headers, CORS preflight, and strict read-only 405 enforcement."""
    _reset_limiter_sync()
    app = seeded_test_db.create_app()

    with TestClient(app) as client:
        preflight = client.options(
            "/api/v1/meta/categories",
            headers={
                "Origin": "http://localhost:3000",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert preflight.status_code == 200
        assert preflight.headers.get("access-control-allow-origin") == "http://localhost:3000"

        res = client.get(
            "/api/v1/meta/categories",
            headers={
                "Origin": "http://localhost:3000",
                "X-Request-ID": "req-meta-cat-001",
            },
        )
        assert res.status_code == 200
        assert res.headers.get("X-Request-ID") == "req-meta-cat-001"
        assert res.headers.get("X-Content-Type-Options") == "nosniff"
        assert res.headers.get("X-Frame-Options") == "DENY"
        assert res.headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"
        assert "X-RateLimit-Limit" in res.headers
        assert "X-RateLimit-Remaining" in res.headers

        for method in ("POST", "PUT", "PATCH", "DELETE"):
            r_disallowed = client.request(method, "/api/v1/meta/categories")
            assert r_disallowed.status_code == 405
            err_body = r_disallowed.json()
            assert err_body["code"] == "METHOD_NOT_ALLOWED"
            assert "error" in err_body and "details" in err_body


@pytest.mark.integration
def test_meta_categories_database_failure_returns_safe_500_without_leaks(
    seeded_test_db: TestDatabaseContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Database failure on GET /api/v1/meta/categories must return safe 500 DATABASE_ERROR without internals."""
    _reset_limiter_sync()

    async def _db_down(*_args, **_kwargs):
        raise OperationalError(
            "SELECT * FROM kategori WHERE is_active = 1",
            {},
            Exception("mysql://root:SuperSecretDbPw@localhost:3306/db_pengaduan_aspirasi"),
        )

    monkeypatch.setattr(CategoryRepository, "list_active", _db_down)
    app = seeded_test_db.create_app()

    with TestClient(app, raise_server_exceptions=False) as client:
        res = client.get("/api/v1/meta/categories")

    assert res.status_code == 500
    body = res.json()
    assert body == {
        "error": "Terjadi kesalahan pada transaksi basis data.",
        "code": "DATABASE_ERROR",
        "details": None,
    }
    serialized = json.dumps(body)
    for secret in ("mysql://", "SuperSecretDbPw", "SELECT", "kategori", "Traceback", "db_pengaduan_aspirasi"):
        assert secret not in serialized
