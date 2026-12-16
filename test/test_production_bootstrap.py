import asyncio

import pytest
from sqlalchemy import func, select

from app.core.config import settings
from app.core.security import verify_password
from app.models.bootstrap_prod import (
    ProductionBootstrapError,
    build_bootstrap_admin_spec_from_env,
    run_production_bootstrap,
)
from app.modules.aspirations.models import Kategori
from app.modules.classification.ml.constants import (
    CANONICAL_CATEGORIES,
    CANONICAL_TARGET_UNITS,
)
from app.modules.master.models import UnitTujuan
from app.modules.users.models import Pengguna, PeranPengguna
import app.models.session as db_session_mod

pytestmark = pytest.mark.usefixtures("unseeded_test_db")


def test_production_bootstrap_populates_canonical_categories_units_and_rbac_without_admin_env(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Running bootstrap_prod without BOOTSTRAP_ADMIN_* populates 9 categories, 13 units, and RBAC even under APP_ENV=production."""
    monkeypatch.setattr(settings, "APP_ENV", "production")
    for key in (
        "BOOTSTRAP_ADMIN_EMAIL",
        "BOOTSTRAP_ADMIN_PASSWORD",
        "BOOTSTRAP_ADMIN_NAME",
        "BOOTSTRAP_ADMIN_NIM",
        "BOOTSTRAP_ADMIN_ROLE",
    ):
        monkeypatch.delenv(key, raising=False)

    first = asyncio.run(run_production_bootstrap())
    assert first.categories_created == len(CANONICAL_CATEGORIES)
    assert first.admin_created == 0
    assert first.admin_skipped == 0

    second = asyncio.run(run_production_bootstrap())
    assert second.categories_created == 0
    assert second.categories_skipped == len(CANONICAL_CATEGORIES)
    assert second.target_units_skipped == len(CANONICAL_TARGET_UNITS)
    assert second.admin_created == 0

    async def _verify_counts() -> tuple[int, int, int]:
        async with db_session_mod.AsyncSessionLocal() as session:
            cat_count = (await session.execute(select(func.count(Kategori.id)))).scalar_one()
            unit_count = (await session.execute(select(func.count(UnitTujuan.id)))).scalar_one()
            user_count = (await session.execute(select(func.count(Pengguna.id)))).scalar_one()
            return int(cat_count), int(unit_count), int(user_count)

    cat_count, unit_count, user_count = asyncio.run(_verify_counts())
    assert cat_count == len(CANONICAL_CATEGORIES)
    assert unit_count == len(CANONICAL_TARGET_UNITS)
    assert user_count == 0


def test_production_bootstrap_creates_initial_admin_idempotently_and_preserves_existing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """bootstrap_prod creates one super_admin with Argon2id hash and never overwrites an existing account."""
    monkeypatch.setattr(settings, "APP_ENV", "production")
    monkeypatch.setenv("BOOTSTRAP_ADMIN_ROLE", "super_admin")
    monkeypatch.setenv("BOOTSTRAP_ADMIN_NAME", "Admin Utama DPM")
    monkeypatch.setenv("BOOTSTRAP_ADMIN_EMAIL", "admin.prod@dpm.ums.ac.id")
    monkeypatch.setenv("BOOTSTRAP_ADMIN_NIM", "ADMPROD001")
    monkeypatch.setenv("BOOTSTRAP_ADMIN_PASSWORD", "ProdInitialAdmin#2026")

    res1 = asyncio.run(run_production_bootstrap())
    assert res1.admin_created == 1
    assert res1.admin_skipped == 0

    # Second run with changed password must preserve existing account and password hash
    monkeypatch.setenv("BOOTSTRAP_ADMIN_PASSWORD", "AnotherStrongPass#9999")
    res2 = asyncio.run(run_production_bootstrap())
    assert res2.admin_created == 0
    assert res2.admin_skipped == 1

    async def _load_admin() -> Pengguna | None:
        async with db_session_mod.AsyncSessionLocal() as session:
            return (
                await session.execute(
                    select(Pengguna).where(Pengguna.email == "admin.prod@dpm.ums.ac.id")
                )
            ).scalar_one_or_none()

    admin = asyncio.run(_load_admin())
    assert admin is not None
    assert admin.peran == PeranPengguna.SUPER_ADMIN
    assert admin.status_aktif is True
    assert verify_password("ProdInitialAdmin#2026", admin.kata_sandi)
    assert not verify_password("AnotherStrongPass#9999", admin.kata_sandi)


def test_production_bootstrap_rejects_weak_or_incomplete_admin_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """bootstrap_prod rejects weak passwords, placeholders, invalid emails, and non-admin roles."""
    base_env = {
        "BOOTSTRAP_ADMIN_ROLE": "super_admin",
        "BOOTSTRAP_ADMIN_NAME": "Admin Utama DPM",
        "BOOTSTRAP_ADMIN_EMAIL": "admin.prod@dpm.ums.ac.id",
        "BOOTSTRAP_ADMIN_NIM": "ADMPROD001",
        "BOOTSTRAP_ADMIN_PASSWORD": "ProdInitialAdmin#2026",
    }

    bad_cases = [
        ("BOOTSTRAP_ADMIN_PASSWORD", ""),
        ("BOOTSTRAP_ADMIN_PASSWORD", "short123"),
        ("BOOTSTRAP_ADMIN_PASSWORD", "alllowercase1234"),
        ("BOOTSTRAP_ADMIN_PASSWORD", "<CHANGE_ME_Admin123>"),
        ("BOOTSTRAP_ADMIN_EMAIL", "not-an-email"),
        ("BOOTSTRAP_ADMIN_ROLE", "mahasiswa"),
        ("BOOTSTRAP_ADMIN_ROLE", "anggota"),
        ("BOOTSTRAP_ADMIN_NAME", "A"),
        ("BOOTSTRAP_ADMIN_NIM", "12"),
    ]

    for bad_key, bad_val in bad_cases:
        for k, v in base_env.items():
            monkeypatch.setenv(k, v)
        monkeypatch.setenv(bad_key, bad_val)
        with pytest.raises(ProductionBootstrapError):
            build_bootstrap_admin_spec_from_env()


def test_production_bootstrap_standalone_import_registers_all_mappers() -> None:
    """Running bootstrap_prod in a fresh Python process configures all SQLAlchemy mappers cleanly."""
    import subprocess
    import sys

    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "from sqlalchemy.orm import configure_mappers; "
                "import app.models.bootstrap_prod; "
                "configure_mappers(); "
                "print('MAPPERS_OK')"
            ),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "MAPPERS_OK" in proc.stdout
