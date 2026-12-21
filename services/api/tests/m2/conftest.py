import os
from datetime import UTC, datetime

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

os.environ.setdefault("CT_ENV", "dev")
from app.core import db as core_db  # noqa: E402
from app.domains.audit import models as _a  # noqa: E402,F401
from app.domains.scoring import models as _s  # noqa: E402,F401
from app.domains.verification import models as _v  # noqa: E402,F401

from . import schema  # noqa: E402

UTC = UTC


@pytest_asyncio.fixture
async def maker(tmp_path):
    eng = create_async_engine(f"sqlite+aiosqlite:///{tmp_path}/m2.db")
    async with eng.begin() as c:
        # M1's real models share Base once merged; keep M2's stand-ins for the tables M2 only reads (see schema.py)
        own = [t for n, t in core_db.Base.metadata.tables.items() if n not in schema.meta.tables]
        await c.run_sync(lambda conn: core_db.Base.metadata.create_all(conn, tables=own))
        await c.run_sync(schema.meta.create_all)
    m = async_sessionmaker(eng, expire_on_commit=False)
    core_db._engine, core_db._sessionmaker = eng, m                              # consumers/jobs use session_scope()
    yield m
    await eng.dispose()
    core_db._engine = core_db._sessionmaker = None


class Bus:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict]] = []

    async def __call__(self, name, payload):
        self.events.append((getattr(name, "value", name), payload))

    def of(self, name: str) -> list[dict]:
        return [p for n, p in self.events if n == name]


@pytest.fixture
def bus() -> Bus:
    return Bus()


def dt(h: float = 0.0) -> datetime:
    from datetime import timedelta
    return datetime(2026, 6, 1, tzinfo=UTC) + timedelta(hours=h)
