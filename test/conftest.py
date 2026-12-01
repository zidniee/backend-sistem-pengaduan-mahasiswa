"""Centralized Pytest fixtures for strictly isolated database testing.

Provisions an isolated MySQL test database once per pytest session (validated via
`test.db_guard`), runs `alembic upgrade head`, rebinds all runtime session/engine
references away from development DB `db_pengaduan_aspirasi`, and guarantees cleanup
via `finally` and an `atexit` backup hook.
"""

import asyncio
import atexit
import os
from pathlib import Path
import subprocess
import sys
from typing import Iterator

import pymysql
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import settings
from app.core.rate_limiter import default_rate_limiter
import app.main as main_mod
import app.models as models_mod
from app.models.base import register_mysql_utc_listener
import app.models.dependencies as deps_mod
from app.models.registry import register_all_models
from app.models.seed import run_initial_seed
import app.models.session as db_session_mod
from db_guard import (
    TestDatabaseContext,
    TestDatabaseTarget,
    resolve_test_database_target,
    validate_test_database_target,
)

BACKEND_ROOT = Path(__file__).resolve().parent.parent


def _mysql_admin_connect(target: TestDatabaseTarget):
    return pymysql.connect(
        host=target.host,
        port=target.port,
        user=target.user,
        password=target.password,
        charset="utf8mb4",
        autocommit=True,
    )


def _drop_isolated_database(
    target: TestDatabaseTarget,
    *,
    dev_database_url: str,
    dev_db_name: str,
) -> None:
    """Re-validate target before dropping so dev/prod databases can never be dropped."""
    safe_target = validate_test_database_target(
        target.async_url,
        app_env="testing",
        dev_database_url=dev_database_url,
        dev_db_name=dev_db_name,
    )
    conn = _mysql_admin_connect(safe_target)
    try:
        with conn.cursor() as cur:
            cur.execute(f"DROP DATABASE IF EXISTS `{safe_target.db_name}`")
    finally:
        conn.close()


def reset_rate_limiter() -> None:
    """Reset shared rate limiter state synchronously between tests."""
    asyncio.run(default_rate_limiter.reset())


@pytest.fixture(scope="session", autouse=True)
def isolated_test_db() -> Iterator[TestDatabaseContext]:
    """Provision an isolated MySQL test DB migrated via Alembic for the entire pytest session."""
    register_all_models()

    orig_dev_url = settings.DATABASE_URL or ""
    orig_dev_db_name = settings.DB_NAME
    orig_app_env = settings.APP_ENV

    target = resolve_test_database_target(
        dev_database_url=orig_dev_url,
        dev_db_name=orig_dev_db_name,
    )

    dropped = {"done": False}

    def _atexit_cleanup() -> None:
        if not dropped["done"]:
            try:
                _drop_isolated_database(
                    target,
                    dev_database_url=orig_dev_url,
                    dev_db_name=orig_dev_db_name,
                )
                dropped["done"] = True
            except Exception:
                pass

    atexit.register(_atexit_cleanup)

    conn = _mysql_admin_connect(target)
    try:
        with conn.cursor() as cur:
            cur.execute(f"DROP DATABASE IF EXISTS `{target.db_name}`")
            cur.execute(
                f"CREATE DATABASE `{target.db_name}` "
                "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
            )
    finally:
        conn.close()

    alembic_env = os.environ.copy()
    alembic_env["DATABASE_URL"] = target.async_url

    mig_proc = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=str(BACKEND_ROOT),
        env=alembic_env,
        capture_output=True,
        text=True,
        check=False,
    )
    if mig_proc.returncode != 0:
        _atexit_cleanup()
        atexit.unregister(_atexit_cleanup)
        raise RuntimeError(
            f"Alembic migration on isolated test DB {target.db_name!r} failed:\n"
            f"{mig_proc.stdout}\n{mig_proc.stderr}"
        )

    test_engine = create_async_engine(target.async_url, poolclass=NullPool)
    register_mysql_utc_listener(test_engine.sync_engine)
    test_session_factory = async_sessionmaker(
        bind=test_engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autocommit=False,
        autoflush=False,
    )

    orig_session_engine = db_session_mod.engine
    orig_session_factory = db_session_mod.AsyncSessionLocal
    orig_models_engine = models_mod.engine
    orig_models_factory = models_mod.AsyncSessionLocal
    orig_deps_factory = deps_mod.AsyncSessionLocal
    orig_main_engine = main_mod.engine
    orig_rl_prefix = settings.RATE_LIMIT_KEY_PREFIX

    db_session_mod.engine = test_engine
    db_session_mod.AsyncSessionLocal = test_session_factory
    models_mod.engine = test_engine
    models_mod.AsyncSessionLocal = test_session_factory
    deps_mod.AsyncSessionLocal = test_session_factory
    main_mod.engine = test_engine
    settings.DATABASE_URL = target.async_url
    settings.DB_NAME = target.db_name
    settings.RATE_LIMIT_KEY_PREFIX = "dpm_ums:pytest_rl:"
    default_rate_limiter.configure_from_settings()

    ctx = TestDatabaseContext(
        target=target,
        db_name=target.db_name,
        url=target.async_url,
        engine=test_engine,
        session_factory=test_session_factory,
        dev_database_url=orig_dev_url,
        dev_db_name=orig_dev_db_name,
    )

    try:
        asyncio.run(ctx.verify_active_connection())
        settings.APP_ENV = "testing"
        try:
            asyncio.run(run_initial_seed())
        finally:
            settings.APP_ENV = orig_app_env
        yield ctx
    finally:
        try:
            try:
                asyncio.run(default_rate_limiter.reset())
            except Exception:
                pass
            asyncio.run(test_engine.dispose())
        finally:
            db_session_mod.engine = orig_session_engine
            db_session_mod.AsyncSessionLocal = orig_session_factory
            models_mod.engine = orig_models_engine
            models_mod.AsyncSessionLocal = orig_models_factory
            deps_mod.AsyncSessionLocal = orig_deps_factory
            main_mod.engine = orig_main_engine
            settings.DATABASE_URL = orig_dev_url
            settings.DB_NAME = orig_dev_db_name
            settings.APP_ENV = orig_app_env
            settings.RATE_LIMIT_KEY_PREFIX = orig_rl_prefix
            default_rate_limiter.configure_from_settings()

            _drop_isolated_database(
                target,
                dev_database_url=orig_dev_url,
                dev_db_name=orig_dev_db_name,
            )
            dropped["done"] = True
            atexit.unregister(_atexit_cleanup)


@pytest.fixture(scope="module")
def seeded_test_db(isolated_test_db: TestDatabaseContext) -> TestDatabaseContext:
    """Provide a deterministically reset and seeded isolated test DB per test module."""
    isolated_test_db.reset_data(seed=True)
    return isolated_test_db


@pytest.fixture(scope="function")
def unseeded_test_db(isolated_test_db: TestDatabaseContext) -> Iterator[TestDatabaseContext]:
    """Provide an empty migrated isolated test DB (restoring seeded state on teardown)."""
    isolated_test_db.reset_data(seed=False)
    try:
        yield isolated_test_db
    finally:
        isolated_test_db.reset_data(seed=True)
