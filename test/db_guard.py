"""Strict safety guards ensuring pytest never connects to or mutates dev/prod databases."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import os
import re
from typing import TYPE_CHECKING, Any, AsyncIterator, Awaitable, Callable, Optional, TypeVar
from urllib.parse import quote, unquote, urlparse

from sqlalchemy import text

from app.core.config import settings

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

T = TypeVar("T")

DEFAULT_ISOLATED_TEST_DB_NAME = "db_pengaduan_aspirasi_pytest"

FORBIDDEN_APP_ENVS: frozenset[str] = frozenset({"production", "prod", "staging"})
FORBIDDEN_DB_NAMES: frozenset[str] = frozenset(
    {
        "db_pengaduan_aspirasi",
        "skripsi",
        "mysql",
        "information_schema",
        "performance_schema",
        "sys",
    }
)
ALLOWED_TEST_DB_SUFFIXES: tuple[str, ...] = ("_test", "_pytest")
_VALID_DB_NAME_PATTERN = re.compile(r"^[a-z0-9_]{3,64}$")
_ALLOWED_MYSQL_SCHEMES: frozenset[str] = frozenset({"mysql", "mysql+asyncmy", "mysql+pymysql"})
_LOOPBACK_HOSTS: frozenset[str] = frozenset({"localhost", "127.0.0.1", "::1"})


class TestDatabaseSafetyError(RuntimeError):
    """Raised when test database configuration violates isolation or safety guards."""

    __test__ = False


@dataclass(frozen=True)
class TestDatabaseTarget:
    """Validated isolated MySQL database target for automated test runs."""

    __test__ = False

    db_name: str
    async_url: str
    host: str
    port: int
    user: str
    password: str


def _normalize_host(host: str) -> str:
    cleaned = host.strip().lower()
    if cleaned in _LOOPBACK_HOSTS:
        return "localhost"
    return cleaned


def _normalize_async_mysql_url(raw_url: str) -> str:
    url = raw_url.strip()
    if url.startswith("mysql://"):
        url = url.replace("mysql://", "mysql+asyncmy://", 1)
    elif url.startswith("mysql+pymysql://"):
        url = url.replace("mysql+pymysql://", "mysql+asyncmy://", 1)
    if "charset=" not in url:
        separator = "&" if "?" in url else "?"
        url = f"{url}{separator}charset=utf8mb4"
    return url


def _parse_mysql_url(raw_url: str) -> tuple[str, str, int, str, str]:
    parsed = urlparse(raw_url.strip())
    scheme = (parsed.scheme or "").lower()
    if scheme not in _ALLOWED_MYSQL_SCHEMES:
        raise TestDatabaseSafetyError(
            f"TEST_DATABASE_URL harus menggunakan skema MySQL yang valid, bukan {scheme!r}."
        )
    host = parsed.hostname or ""
    if not host:
        raise TestDatabaseSafetyError("TEST_DATABASE_URL wajib mencantumkan hostname MySQL.")
    try:
        port = int(parsed.port or 3306)
    except ValueError as exc:
        raise TestDatabaseSafetyError("Port pada TEST_DATABASE_URL tidak valid.") from exc

    db_name = unquote((parsed.path or "").lstrip("/")).strip()
    if not db_name or "/" in db_name:
        raise TestDatabaseSafetyError("Nama database pada TEST_DATABASE_URL tidak valid atau kosong.")

    user = unquote(parsed.username or "")
    password = unquote(parsed.password or "")
    return db_name, host, port, user, password


def validate_test_database_target(
    target_url: str,
    *,
    app_env: Optional[str] = None,
    dev_database_url: Optional[str] = None,
    dev_db_name: Optional[str] = None,
) -> TestDatabaseTarget:
    """Validate that a test database URL is strictly isolated from dev/production databases."""
    resolved_env = (app_env if app_env is not None else settings.APP_ENV or "").strip().lower()
    if resolved_env in FORBIDDEN_APP_ENVS:
        raise TestDatabaseSafetyError(
            f"Pengujian database diblokir pada lingkungan APP_ENV={resolved_env!r}."
        )

    if not isinstance(target_url, str) or not target_url.strip():
        raise TestDatabaseSafetyError("URL database testing tidak boleh kosong.")

    db_name, host, port, user, password = _parse_mysql_url(target_url)
    normalized_name = db_name.lower()

    if not _VALID_DB_NAME_PATTERN.match(normalized_name) or db_name != normalized_name:
        raise TestDatabaseSafetyError(
            f"Nama database testing {db_name!r} tidak valid (harus huruf kecil/angka/underscore, 3-64 karakter)."
        )

    if normalized_name in FORBIDDEN_DB_NAMES:
        raise TestDatabaseSafetyError(
            f"Database {db_name!r} terlarang untuk pengujian karena merupakan database development/referensi/sistem."
        )

    if "prod" in normalized_name:
        raise TestDatabaseSafetyError(
            f"Database {db_name!r} ditolak karena mengandung kata 'prod'."
        )

    if not normalized_name.endswith(ALLOWED_TEST_DB_SUFFIXES):
        raise TestDatabaseSafetyError(
            f"Nama database testing {db_name!r} wajib berakhiran salah satu dari {ALLOWED_TEST_DB_SUFFIXES}."
        )

    resolved_dev_name = (dev_db_name if dev_db_name is not None else settings.DB_NAME or "").strip().lower()
    if resolved_dev_name and normalized_name == resolved_dev_name:
        raise TestDatabaseSafetyError(
            f"Database testing {db_name!r} tidak boleh sama dengan DB_NAME development ({resolved_dev_name!r})."
        )

    resolved_dev_url = dev_database_url if dev_database_url is not None else settings.DATABASE_URL
    if resolved_dev_url:
        dev_url_db, dev_host, dev_port, _, _ = _parse_mysql_url(resolved_dev_url)
        if (
            _normalize_host(host) == _normalize_host(dev_host)
            and port == dev_port
            and normalized_name == dev_url_db.lower()
        ):
            raise TestDatabaseSafetyError(
                f"Target database testing ({host}:{port}/{db_name}) identik dengan DATABASE_URL development."
            )

    return TestDatabaseTarget(
        db_name=db_name,
        async_url=_normalize_async_mysql_url(target_url),
        host=host,
        port=port,
        user=user,
        password=password,
    )


def resolve_test_database_target(
    *,
    explicit_url: Optional[str] = None,
    default_db_name: str = DEFAULT_ISOLATED_TEST_DB_NAME,
    dev_database_url: Optional[str] = None,
    dev_db_name: Optional[str] = None,
) -> TestDatabaseTarget:
    """Resolve TEST_DATABASE_URL (or safe default isolated DB) and validate all safety guards."""
    raw_url = explicit_url or os.getenv("TEST_DATABASE_URL") or settings.TEST_DATABASE_URL
    if raw_url and raw_url.strip():
        candidate_url = raw_url.strip()
    else:
        encoded_user = quote(settings.DB_USER, safe="")
        encoded_password = quote(settings.DB_PASSWORD, safe="")
        candidate_url = (
            f"mysql+asyncmy://{encoded_user}:{encoded_password}"
            f"@{settings.DB_HOST}:{settings.DB_PORT}/{default_db_name}?charset=utf8mb4"
        )

    return validate_test_database_target(
        candidate_url,
        app_env=settings.APP_ENV,
        dev_database_url=dev_database_url if dev_database_url is not None else settings.DATABASE_URL,
        dev_db_name=dev_db_name if dev_db_name is not None else settings.DB_NAME,
    )


@dataclass
class TestDatabaseContext:
    """Handle to the active isolated test database, session factory, and helpers."""

    __test__ = False

    target: TestDatabaseTarget
    db_name: str
    url: str
    engine: AsyncEngine
    session_factory: async_sessionmaker[AsyncSession]
    dev_database_url: str
    dev_db_name: str

    async def verify_active_connection(self) -> str:
        """Confirm live DB connection points strictly to the isolated test DB."""
        async with self.session_factory() as session:
            active_db = str((await session.execute(text("SELECT DATABASE()"))).scalar_one())
        if active_db != self.db_name or active_db.lower() in FORBIDDEN_DB_NAMES:
            raise TestDatabaseSafetyError(
                f"Koneksi aktif menunjuk ke {active_db!r}, bukan database testing terisolasi {self.db_name!r}."
            )
        return active_db

    async def run_async(self, coro_fn: Callable[[AsyncSession], Awaitable[T]]) -> T:
        """Execute an async DB coroutine inside a fresh session on the isolated test DB."""
        async with self.session_factory() as session:
            return await coro_fn(session)

    def run_sync(self, coro_fn: Callable[[AsyncSession], Awaitable[T]]) -> T:
        """Execute an async DB coroutine synchronously against the isolated test DB."""
        return asyncio.run(self.run_async(coro_fn))

    def create_app(self):
        """Build a FastAPI app whose get_db dependency is bound strictly to this isolated test DB."""
        from app.main import create_app
        import app.models.dependencies as deps_mod

        application = create_app()
        session_factory = self.session_factory

        async def _override_get_db() -> AsyncIterator[AsyncSession]:
            async with session_factory() as session:
                try:
                    yield session
                except Exception:
                    await session.rollback()
                    raise

        application.dependency_overrides[deps_mod.get_db] = _override_get_db
        return application

    def reset_data(self, *, seed: bool = True) -> None:
        """Clear all rows in topological FK order inside the isolated test DB and optionally re-seed."""
        from app.models.base import Base
        from app.models.registry import register_all_models
        from app.models.seed import run_initial_seed

        register_all_models()

        async def _clear_and_optionally_seed() -> None:
            active_db = await self.verify_active_connection()
            assert active_db == self.db_name
            async with self.session_factory() as session:
                async with session.begin():
                    for table in reversed(Base.metadata.sorted_tables):
                        await session.execute(table.delete())
            if seed:
                orig_env = settings.APP_ENV
                settings.APP_ENV = "testing"
                try:
                    await run_initial_seed()
                finally:
                    settings.APP_ENV = orig_env

        asyncio.run(_clear_and_optionally_seed())

    def __getitem__(self, key: str) -> Any:
        """Dict-style compatibility accessor (`ctx['session_factory']`, `ctx['db_name']`, `ctx['url']`)."""
        return getattr(self, key)
