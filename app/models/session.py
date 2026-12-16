from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import prepare_async_mysql_engine_target, settings
from app.models.base import register_mysql_utc_listener

_engine_url, _engine_connect_args = prepare_async_mysql_engine_target(
    settings.DATABASE_URL,
    ssl_mode=settings.DB_SSL_MODE,
    ssl_ca=settings.DB_SSL_CA,
)

# Create asynchronous database engine for MySQL using asyncmy driver
engine: AsyncEngine = create_async_engine(
    _engine_url,
    connect_args=_engine_connect_args,
    pool_size=20,
    max_overflow=30,
    pool_pre_ping=True,
    pool_recycle=3600,
    echo=settings.DATABASE_ECHO,
)

register_mysql_utc_listener(engine.sync_engine)

# Async session factory
AsyncSessionLocal: async_sessionmaker[AsyncSession] = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autocommit=False,
    autoflush=False,
)
