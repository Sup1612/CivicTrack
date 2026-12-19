"""OWNER: M3. The one place where M3's API touches parts owned by M1 and M2.

Anything a teammate has not delivered yet answers with 503 and says who is needed. Nothing is replaced by a fake.
Set CT_M3_LIVE=true once the database is migrated. Until then the two old stub routes keep serving fixtures.
"""

import inspect
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from functools import cache
from importlib import import_module
from typing import Any

from civictrack_contracts import EventName
from civictrack_contracts.interfaces import BeliefSampler, Ledger
from civictrack_contracts.models import EvidenceIn
from fastapi import HTTPException
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import settings
from app.core.events import publish


class M3Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CT_M3_", env_file=".env", extra="ignore")
    live: bool = False


m3_settings = M3Settings()


class NotReady(HTTPException):
    def __init__(self, what: str) -> None:
        super().__init__(503, detail=f"not available yet: {what}")


def require_live() -> None:
    """Route dependency: refuse instead of inventing data while the database is not connected."""
    if not m3_settings.live:
        raise NotReady("M3 database routes (set CT_M3_LIVE=true after the migrations)")


@cache
def engine() -> AsyncEngine:
    # No pool: Celery jobs run in their own event loops, and asyncpg connections cannot move between loops.
    return create_async_engine(settings.database_url, poolclass=NullPool)


@asynccontextmanager
async def transaction() -> AsyncIterator[AsyncConnection]:
    async with engine().begin() as connection:
        yield connection


_ledger: Ledger | None = None


def set_ledger(ledger: Ledger) -> None:
    """Called once at start-up with M1's Ledger implementation."""
    global _ledger
    _ledger = ledger


def get_ledger() -> Ledger:
    if _ledger is None:
        raise NotReady("M1's Ledger (connect it with set_ledger)")
    return _ledger


def belief_sampler() -> BeliefSampler:
    """M2's module has a matching draw() function, so the module itself fulfils the protocol."""
    sampler: BeliefSampler = import_module("ct_belief.sampling")
    return sampler


async def record_evidence(evidence: EvidenceIn) -> Any:
    """M1's documented public function. Only M1 writes the evidence table."""
    function = _teammate("app.domains.channels.ingest", "record_evidence", "M1")
    result = function(evidence)
    return await result if inspect.isawaitable(result) else result


def sample_to_vote() -> Callable[..., Any]:
    return _teammate("ct_belief.evidence_map", "sample_to_vote", "M2")


def _teammate(module: str, name: str, owner: str) -> Callable[..., Any]:
    try:
        function: Callable[..., Any] = getattr(import_module(module), name)
    except (ModuleNotFoundError, AttributeError) as e:
        raise NotReady(f"{owner}'s {module}.{name}") from e
    return function


Publish = Callable[[EventName, dict[str, Any]], Awaitable[Any]]


def publisher() -> Publish:
    return publish
