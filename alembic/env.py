import asyncio
import os
import sys
from logging.config import fileConfig
from pathlib import Path

from alembic import context
from dotenv import load_dotenv
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

# Ensure root workspace directory is in sys.path
root_dir = Path(__file__).resolve().parents[1]
if str(root_dir) not in sys.path:
    sys.path.append(str(root_dir))

# Load environment variables from ENV_FILE override or default .env file
_raw_env_file = os.getenv("ENV_FILE", "").strip()
_env_path = (
    (Path(_raw_env_file) if Path(_raw_env_file).is_absolute() else (root_dir / _raw_env_file))
    if _raw_env_file
    else (root_dir / ".env")
)
load_dotenv(dotenv_path=_env_path)

# this is the Alembic Config object, which provides
# access to the values within the .ini file in use.
config = context.config

# Interpret the config file for Python logging.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# Set database URL dynamically from environment or settings
database_url = os.getenv("DATABASE_URL")
if not database_url:
    try:
        from app.core.config import settings
        database_url = settings.DATABASE_URL
    except Exception:
        database_url = None

if database_url:
    # Ensure URL uses asyncmy driver for async engine
    if database_url.startswith("mysql://"):
        database_url = database_url.replace("mysql://", "mysql+asyncmy://", 1)
    elif database_url.startswith("mysql+pymysql://"):
        database_url = database_url.replace("mysql+pymysql://", "mysql+asyncmy://", 1)
    config.set_main_option("sqlalchemy.url", database_url)

# Model's MetaData object for 'autogenerate' support
target_metadata = None

try:
    from app.models.base import Base
    from app.models.registry import register_all_models

    register_all_models()
    target_metadata = Base.metadata
except ImportError:
    try:
        from app.models import Base

        target_metadata = Base.metadata
    except ImportError:
        target_metadata = None


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode."""
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
    )

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """Run migrations in 'online' mode with async engine."""
    from app.core.config import prepare_async_mysql_engine_target, settings
    from app.models.base import register_mysql_utc_listener

    section = dict(config.get_section(config.config_ini_section, {}))
    clean_url, connect_args = prepare_async_mysql_engine_target(
        section.get("sqlalchemy.url") or settings.DATABASE_URL,
        ssl_mode=os.getenv("DB_SSL_MODE") or settings.DB_SSL_MODE,
        ssl_ca=os.getenv("DB_SSL_CA") or settings.DB_SSL_CA,
    )
    section["sqlalchemy.url"] = clean_url

    connectable = async_engine_from_config(
        section,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        connect_args=connect_args,
    )
    register_mysql_utc_listener(connectable.sync_engine)

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode."""
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
