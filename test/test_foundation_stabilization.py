"""Regression tests for Phase 2.0.1 Foundation Stabilization.

Guards against:
1. Circular imports when importing any domain model module or RBAC policy standalone.
2. Incomplete ORM model registration in Base.metadata or Alembic schema drift.
3. Unsafe TEST_DATABASE_URL / APP_ENV targets pointing to dev, reference, or prod databases.
4. Any runtime session factory leaking back to development DB `db_pengaduan_aspirasi`.
"""

import asyncio
import os
from pathlib import Path
import subprocess
import sys

import pytest
from sqlalchemy import text

import app.models as models_mod
import app.models.dependencies as deps_mod
import app.models.session as db_session_mod
from db_guard import (
    FORBIDDEN_DB_NAMES,
    TestDatabaseContext,
    TestDatabaseSafetyError,
    validate_test_database_target,
)

BACKEND_ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.unit
def test_standalone_model_and_policy_imports_have_no_circular_import() -> None:
    """Every domain model module, RBAC policy, and FastAPI entrypoint must import cleanly standalone."""
    import_statements = [
        "from app.modules.master.models import Fakultas, ProgramStudi, LokasiKejadian",
        "from app.modules.master.router import router as master_router",
        "from app.modules.aspirations.models import Kategori, Aspirasi, Lampiran, SurveiKepuasan",
        "from app.modules.rbac.policies import DEFAULT_ROLE_PERMISSION_MATRIX, PERMISSION_DEFINITIONS, ROLE_DEFINITIONS",
        "from app.modules.users.models import Pengguna, ProfilPengurus, ProfilMahasiswa, PeranPengguna, KetersediaanPengurus",
        "from app.modules.auth.models import SesiPengguna, RiwayatRefreshToken",
        "from app.modules.rbac.models import Role, Permission, RolePermission",
        "from app.modules.classification.models import PrediksiML, RiwayatValidasiKlasifikasi",
        "from app.modules.classification.ml.constants import CANONICAL_CATEGORIES, CANONICAL_TARGET_UNITS",
        "from app.modules.classification.ml.preprocessing import IndonesianTextPreprocessor, PreprocessingConfig",
        "from app.modules.classification.ml.loader import ArtifactLoader, ModelArtifactManifest",
        "from app.modules.classification.ml.predictor import PredictionOutcome",
        "from app.modules.classification.ml.pipeline import LinearSvmPipeline, ModelRegistry, default_model_registry",
        "from app.modules.classification.experiments.dataset import DatasetRecord, anonymize_text, audit_dataset, prepare_target_dataset",
        "from app.modules.classification.experiments.experiments import run_linear_svm_experiment, evaluate_preprocessing_impact, export_verified_artifact_bundle",
        "from app.modules.classification.experiments.exporter import save_artifact_bundle",
        "from app.modules.classification.api.schemas import ValidateClassificationRequest, ReclassifyAspirationResponse",
        "from app.modules.classification.repositories.classification_repository import ClassificationRepository",
        "from app.modules.classification.services.classification_service import ClassificationService",
        "from app.modules.classification.api.router import router as classification_router",
        "import sys; from app.main import app; assert 'app.modules.classification.experiments' not in sys.modules",
        "from app.modules.workflow.models import RiwayatStatus, RiwayatPenugasan",
        "from app.modules.workflow.dependencies import AspirationViewAuth, CaseReadAuth",
        "from app.modules.workflow.transitions import validate_case_status_transition",
        "from app.modules.workflow.router import router as workflow_router",
        "from app.modules.dashboard.schemas import DashboardSummaryResponse, DashboardTeamResponse",
        "from app.modules.dashboard.repository import DashboardRepository",
        "from app.modules.dashboard.service import DashboardService",
        "from app.modules.dashboard.router import router as dashboard_router",
        "from app.modules.reports.schemas import ReportPreviewResponse, ResolvedReportContext",
        "from app.modules.reports.repository import ReportsRepository",
        "from app.modules.reports.analytics import AnalyticsCore",
        "from app.modules.reports.exporters import sanitize_csv_cell, sanitize_pdf_text",
        "from app.modules.reports.service import ReportsService",
        "from app.modules.reports.router import router as reports_router",
        "from app.modules.advocacy.models import Audiensi, AudiensiAspirasi, RekomendasiIsu, RiwayatEkspor, AgendaParlemen",
        "from app.modules.advocacy.dependencies import AdvocacyManageAuth, CsrfProtection",
        "from app.modules.advocacy.schemas import AudienceCreateRequest, AudienceListResponse, IssueCreateRequest, IssueMappingResponse, AgendaCreateRequest",
        "from app.modules.advocacy.repository import AdvocacyRepository",
        "from app.modules.advocacy.service import AdvocacyService",
        "from app.modules.advocacy.router import router as advocacy_router",
        "from app.main import app; assert len(app.openapi()['paths']) == 56",
    ]
    for stmt in import_statements:
        proc = subprocess.run(
            [sys.executable, "-c", stmt],
            cwd=str(BACKEND_ROOT),
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, f"Standalone import failed for {stmt!r}:\n{proc.stderr}"


@pytest.mark.integration
def test_base_metadata_and_alembic_detect_all_20_models(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """Base.metadata must expose all 25 tables in fresh process and Alembic check must report zero drift."""
    meta_proc = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "from app.models import Base; "
                "tables = sorted(Base.metadata.tables.keys()); "
                "assert len(tables) == 25, f'Expected 25 tables, got {len(tables)}: {tables}'"
            ),
        ],
        cwd=str(BACKEND_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert meta_proc.returncode == 0, f"Base.metadata check failed:\n{meta_proc.stderr}"

    alembic_env = os.environ.copy()
    alembic_env["DATABASE_URL"] = isolated_test_db.url
    alembic_proc = subprocess.run(
        [sys.executable, "-m", "alembic", "check"],
        cwd=str(BACKEND_ROOT),
        env=alembic_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert alembic_proc.returncode == 0, (
        f"Alembic check against isolated test DB failed:\n"
        f"{alembic_proc.stdout}\n{alembic_proc.stderr}"
    )


@pytest.mark.unit
def test_database_guard_rejects_dev_prod_and_unsafe_targets() -> None:
    """Database guard must fail closed on dev DB, reference DB, prod env, and unsafe DB names."""
    dev_url = "mysql+asyncmy://root:@localhost:3306/db_pengaduan_aspirasi?charset=utf8mb4"

    # Valid isolated targets must pass
    valid = validate_test_database_target(
        "mysql+asyncmy://root:@127.0.0.1:3306/db_pengaduan_aspirasi_test?charset=utf8mb4",
        app_env="testing",
        dev_database_url=dev_url,
        dev_db_name="db_pengaduan_aspirasi",
    )
    assert valid.db_name == "db_pengaduan_aspirasi_test"

    valid_pytest = validate_test_database_target(
        "mysql://root:@localhost:3306/dpm_ci_pytest",
        app_env="development",
        dev_database_url=dev_url,
        dev_db_name="db_pengaduan_aspirasi",
    )
    assert valid_pytest.db_name == "dpm_ci_pytest"
    assert valid_pytest.async_url.startswith("mysql+asyncmy://")
    assert "charset=utf8mb4" in valid_pytest.async_url

    unsafe_cases = [
        # Dev database directly even in testing env
        ("mysql+asyncmy://root:@localhost:3306/db_pengaduan_aspirasi", "testing", "db_pengaduan_aspirasi"),
        # Dev database via 127.0.0.1 loopback alias
        ("mysql+asyncmy://root:@127.0.0.1:3306/db_pengaduan_aspirasi", "testing", "db_pengaduan_aspirasi"),
        # Legacy reference database
        ("mysql+asyncmy://root:@localhost:3306/skripsi", "testing", "db_pengaduan_aspirasi"),
        # Production or staging environment even with _test suffix
        ("mysql+asyncmy://root:@localhost:3306/db_pengaduan_aspirasi_test", "production", "db_pengaduan_aspirasi"),
        ("mysql+asyncmy://root:@localhost:3306/db_pengaduan_aspirasi_test", "staging", "db_pengaduan_aspirasi"),
        # Database name containing 'prod'
        ("mysql+asyncmy://root:@localhost:3306/db_prod_test", "testing", "db_pengaduan_aspirasi"),
        # Missing mandatory _test / _pytest suffix
        ("mysql+asyncmy://root:@localhost:3306/db_pengaduan_aspirasi_dev", "testing", "db_pengaduan_aspirasi"),
        # MySQL system schema
        ("mysql+asyncmy://root:@localhost:3306/mysql", "testing", "db_pengaduan_aspirasi"),
        # Same name as configured dev_db_name even if ending in _test
        ("mysql+asyncmy://root:@localhost:3306/custom_test", "testing", "custom_test"),
        # Non-MySQL scheme
        ("sqlite:///tmp/local_test.db", "testing", "db_pengaduan_aspirasi"),
        # Invalid characters / SQL injection attempt
        ("mysql+asyncmy://root:@localhost:3306/bad;drop_test", "testing", "db_pengaduan_aspirasi"),
        # Empty URL
        ("", "testing", "db_pengaduan_aspirasi"),
    ]
    for bad_url, env_name, dev_name in unsafe_cases:
        with pytest.raises(TestDatabaseSafetyError):
            validate_test_database_target(
                bad_url,
                app_env=env_name,
                dev_database_url=dev_url,
                dev_db_name=dev_name,
            )


@pytest.mark.integration
def test_runtime_sessions_strictly_isolated_from_dev_database(
    isolated_test_db: TestDatabaseContext,
) -> None:
    """All runtime session factories must be bound to the isolated test DB, never dev DB."""

    async def _check_all_factories() -> None:
        factories = (
            isolated_test_db.session_factory,
            db_session_mod.AsyncSessionLocal,
            models_mod.AsyncSessionLocal,
            deps_mod.AsyncSessionLocal,
        )
        for factory in factories:
            async with factory() as session:
                active_db = str((await session.execute(text("SELECT DATABASE()"))).scalar_one())
            assert active_db == isolated_test_db.db_name
            assert active_db.lower() not in FORBIDDEN_DB_NAMES
            assert active_db != "db_pengaduan_aspirasi"

    asyncio.run(_check_all_factories())
