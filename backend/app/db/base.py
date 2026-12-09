"""SQLAlchemy async engine, session factory, and declarative base."""
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.pool import NullPool

from app.core.config import settings

_engine_kwargs: dict = {
    "echo": settings.APP_ENV == "development" and not settings.DB_DISABLE_POOL,
    "pool_pre_ping": True,
}
if settings.DATABASE_URL.startswith("sqlite"):
    # SQLite is used by the test suite; queue-pool arguments are invalid.
    pass
elif settings.DB_DISABLE_POOL:
    # Celery tasks call asyncio.run() per task, so pooled connections would be
    # tied to a closed event loop. Workers set DB_DISABLE_POOL=true.
    _engine_kwargs["poolclass"] = NullPool
else:
    _engine_kwargs.update(pool_size=10, max_overflow=20)

engine = create_async_engine(settings.DATABASE_URL, **_engine_kwargs)

AsyncSessionLocal = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autocommit=False,
    autoflush=False,
)


class Base(DeclarativeBase):
    pass


async def get_db() -> AsyncSession:
    """FastAPI dependency that yields an async database session."""
    async with AsyncSessionLocal() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()
