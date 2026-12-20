"""OWNER: M1 (minimal scaffold-provided version so domains can persist; M1 extends: pooling, pgbouncer, health, telemetry).
Async SQLAlchemy 2 engine/session + declarative Base shared by every member's models."""
from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.core.config import settings


class Base(DeclarativeBase):
    pass


_engine: AsyncEngine | None = None
_maker: async_sessionmaker[AsyncSession] | None = None


def get_engine() -> AsyncEngine:
    global _engine, _maker
    if _engine is None:
        _engine = create_async_engine(settings.database_url, pool_pre_ping=True)
        _maker = async_sessionmaker(_engine, expire_on_commit=False)
    return _engine


def session_maker() -> async_sessionmaker[AsyncSession]:
    get_engine()
    assert _maker is not None
    return _maker


async def get_session() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency."""
    async with session_maker()() as s:
        yield s


@asynccontextmanager
async def session_scope() -> AsyncIterator[AsyncSession]:
    """For consumers/jobs: commit on success, rollback on error."""
    async with session_maker()() as s:
        try:
            yield s
            await s.commit()
        except Exception:
            await s.rollback()
            raise
