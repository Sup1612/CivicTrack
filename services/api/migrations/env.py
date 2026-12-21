"""OWNER: M1. Alembic environment (async). URL from CT_DATABASE_URL."""
import asyncio

from alembic import context
from app.core import all_models  # noqa: F401
from app.core.config import settings
from app.core.db import Base
from sqlalchemy.ext.asyncio import create_async_engine

target_metadata = Base.metadata


def run_offline() -> None:
    context.configure(url=settings.database_url, target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def _do(conn) -> None:  # type: ignore[no-untyped-def]
    context.configure(connection=conn, target_metadata=target_metadata, transaction_per_migration=True)
    with context.begin_transaction():
        context.run_migrations()


async def run_online() -> None:
    eng = create_async_engine(settings.database_url)
    async with eng.connect() as conn:
        await conn.run_sync(_do)
    await eng.dispose()


if context.is_offline_mode():
    run_offline()
else:
    asyncio.run(run_online())
