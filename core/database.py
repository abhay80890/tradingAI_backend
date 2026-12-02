"""
Async and Sync Database setup for SQLAlchemy 2.0 with asyncpg.
Configured with high-concurrency connection pooling (pool_size, max_overflow, pool_recycle)
and safe context-managed async session generation to prevent memory leaks and handle spike load.
"""
from typing import AsyncGenerator, Generator
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, DeclarativeBase, Session
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession

from core.config import settings

class Base(DeclarativeBase):
    """Base class for all SQLAlchemy declarative models."""
    pass

# =============================================================================
# 1. High-Performance Async Connection Pool (asyncpg)
# =============================================================================
async_engine = create_async_engine(
    settings.ASYNC_DATABASE_URL,
    pool_size=settings.DB_POOL_SIZE,
    max_overflow=settings.DB_MAX_OVERFLOW,
    pool_timeout=settings.DB_POOL_TIMEOUT,
    pool_recycle=settings.DB_POOL_RECYCLE,
    pool_pre_ping=True,  # Proactively test connection vitality to prevent deadlocks
    echo=settings.DEBUG,
)

AsyncSessionLocal = async_sessionmaker(
    bind=async_engine,
    class_=AsyncSession,
    autocommit=False,
    autoflush=False,
    expire_on_commit=False,  # Essential for async: prevents lazy-load attribute expiry errors
)

async def get_async_db() -> AsyncGenerator[AsyncSession, None]:
    """
    FastAPI async dependency yielding an AsyncSession.
    Guarantees session rollback on error and proper closure via async context manager.
    """
    async with AsyncSessionLocal() as session:
        try:
            yield session
        except Exception:
            await session.rollback()
            raise
        finally:
            await session.close()


# =============================================================================
# 2. Synchronous Fallback Engine (for Alembic migrations and legacy sync tasks)
# =============================================================================
sync_engine = create_engine(
    settings.DATABASE_URL,
    pool_size=settings.DB_POOL_SIZE,
    max_overflow=settings.DB_MAX_OVERFLOW,
    pool_timeout=settings.DB_POOL_TIMEOUT,
    pool_recycle=settings.DB_POOL_RECYCLE,
    pool_pre_ping=True,
)

SessionLocal = sessionmaker(
    bind=sync_engine,
    autocommit=False,
    autoflush=False,
    expire_on_commit=False,
)

# Backwards compatibility alias
engine = sync_engine

def get_db() -> Generator[Session, None, None]:
    """
    Sync session dependency using context management for deterministic closure.
    """
    db = SessionLocal()
    try:
        yield db
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
