"""Database layer: engine, session factory, and business schema bootstrap (FR-019).

PostgreSQL is the authoritative store for structured business data. For local unit
testing without infrastructure, DATABASE_URL may point at SQLite; the production
target is PostgreSQL via asyncpg.
"""
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.config import get_settings


class Base(DeclarativeBase):
    pass


settings = get_settings()
engine = create_async_engine(settings.database_url, echo=False, pool_pre_ping=True)
async_session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def get_db():
    """FastAPI dependency yielding an async session."""
    async with async_session_factory() as session:
        yield session


async def init_db() -> None:
    """Create all tables (users, documents, conversations, evaluation runs, business data)."""
    from app.models import orm  # noqa: F401  (register models)
    from app.database.business_schema import create_business_tables

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await create_business_tables(engine)
