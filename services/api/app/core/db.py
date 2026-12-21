"""OWNER: M1. Async SQLAlchemy engine/session + portable column types.

Production runs on PostgreSQL 16 + PostGIS. The ORM keeps lon/lat as plain floats; the Alembic migration adds a
generated `geom geometry(Point,4326)` column (+ GiST index) on every spatial table, so M3, Martin tiles and raw
PostGIS SQL see a real geometry while unit tests can run the same ORM code on SQLite (aiosqlite)."""
from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, DateTime, Text, TypeDecorator
from sqlalchemy.dialects.postgresql import ARRAY, BYTEA, JSONB
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.types import LargeBinary

from app.core.config import settings


class Base(DeclarativeBase):
    pass


class StrList(TypeDecorator[list[str]]):
    """text[] on PostgreSQL, JSON list elsewhere."""

    impl = JSON
    cache_ok = True

    def load_dialect_impl(self, dialect: Any) -> Any:
        if dialect.name == "postgresql":
            return dialect.type_descriptor(ARRAY(Text))
        return dialect.type_descriptor(JSON())

    def process_result_value(self, value: Any, dialect: Any) -> list[str]:
        return list(value or [])


class UtcDateTime(TypeDecorator[datetime]):
    """timestamptz on PostgreSQL; on SQLite stored naive-UTC and returned tz-aware, so comparisons never mix."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Any) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        value = value.astimezone(UTC)
        return value if dialect.name == "postgresql" else value.replace(tzinfo=None)

    def process_result_value(self, value: datetime | None, dialect: Any) -> datetime | None:
        if value is None:
            return None
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def utcnow() -> datetime:
    return datetime.now(UTC)


JsonB = JSON().with_variant(JSONB(), "postgresql")
Bytes = LargeBinary().with_variant(BYTEA(), "postgresql")

_engine: AsyncEngine | None = None
_sessionmaker: async_sessionmaker[AsyncSession] | None = None


def init_engine(url: str | None = None, **kw: Any) -> AsyncEngine:
    global _engine, _sessionmaker
    url = url or settings.database_url
    if url.startswith("postgresql"):
        kw.setdefault("pool_size", 10)
        kw.setdefault("max_overflow", 20)
        kw.setdefault("pool_pre_ping", True)
        if "pgbouncer" in url or ":6432" in url:  # transaction pooling: asyncpg must not cache prepared statements
            kw.setdefault("connect_args", {"statement_cache_size": 0, "prepared_statement_cache_size": 0})
    _engine = create_async_engine(url, **kw)
    _sessionmaker = async_sessionmaker(_engine, expire_on_commit=False)
    return _engine


def engine() -> AsyncEngine:
    if _engine is None:
        init_engine()
    assert _engine is not None
    return _engine


def sessionmaker() -> async_sessionmaker[AsyncSession]:
    if _sessionmaker is None:
        init_engine()
    assert _sessionmaker is not None
    return _sessionmaker


def is_postgres(session: AsyncSession) -> bool:
    bind = session.bind
    return bind is not None and bind.dialect.name == "postgresql"


async def get_session() -> AsyncIterator[AsyncSession]:
    """FastAPI dependency: one session per request; routes commit explicitly."""
    async with sessionmaker()() as s:
        yield s


@asynccontextmanager
async def session_scope() -> AsyncIterator[AsyncSession]:
    """For consumers/jobs (M2/M3): commit on success, rollback on error."""
    async with sessionmaker()() as s:
        try:
            yield s
            await s.commit()
        except Exception:
            await s.rollback()
            raise


# Aliases kept for modules written against the scaffold's minimal db.py.
get_engine = engine
session_maker = sessionmaker
