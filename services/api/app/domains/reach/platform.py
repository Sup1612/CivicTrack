"""OWNER: M3. The one place where M3's API touches parts owned by M1 and M2.

Anything a teammate has not delivered yet answers with 503 and says who is needed. Nothing is replaced by a fake.
Set CT_M3_LIVE=true once the database is migrated. Until then the two old stub routes keep serving fixtures.
"""

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from functools import cache
from importlib import import_module
from typing import Annotated, Any

from civictrack_contracts import EventName
from civictrack_contracts.enums import Role
from civictrack_contracts.interfaces import BeliefSampler, Ledger
from civictrack_contracts.models import EvidenceIn, LedgerEntry
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, AsyncSession, create_async_engine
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


# ---------------------------------------------------------------- login (M1's app.core.security)
_bearer = HTTPBearer(auto_error=False)


async def signed_in(
    request: Request, token: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)]
) -> Any:
    """M1's Principal of the caller. 503 while M3 is switched off or M1's login is missing, 401 without a token."""
    if not m3_settings.live:
        raise NotReady("M3 database routes (set CT_M3_LIVE=true after the migrations)")
    return await _teammate("app.core.security", "current_principal", "M1")(request, token)


async def staff(user: Annotated[Any, Depends(signed_in)]) -> Any:
    return _allow(user, "STAFF_ROLES")


async def officer(user: Annotated[Any, Depends(signed_in)]) -> Any:
    return _allow(user, "OFFICER_ROLES")


async def staff_or_stub(
    request: Request, token: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)]
) -> Any:
    """For the two routes that serve fixtures while M3 is switched off."""
    return _allow(await signed_in(request, token), "STAFF_ROLES") if m3_settings.live else None


def _allow(user: Any, group: str) -> Any:
    if user.role != Role.ADMIN and user.role not in _teammate("app.core.security", group, "M1"):
        raise HTTPException(403, f"role {user.role} not allowed")
    return user


@cache
def engine() -> AsyncEngine:
    # No pool: Celery jobs run in their own event loops, and asyncpg connections cannot move between loops.
    return create_async_engine(settings.database_url, poolclass=NullPool)


@asynccontextmanager
async def transaction() -> AsyncIterator[AsyncConnection]:
    async with engine().begin() as connection:
        yield connection


class _DbLedger:
    """M1's ledger. Every call is its own transaction."""

    def __init__(self) -> None:
        self._session = _teammate("app.core.ledger_repo", "ledger_session", "M1")

    async def append(self, kind: str, ref_id: str, payload: dict[str, Any]) -> LedgerEntry:
        async with self._session() as ledger:
            entry: LedgerEntry = await ledger.append(kind, ref_id, payload)
        return entry

    async def verify_chain(self, start_seq: int = 0, end_seq: int | None = None) -> bool:
        async with self._session() as ledger:
            return bool(await ledger.verify_chain(start_seq, end_seq))


def get_ledger() -> Ledger:
    return _DbLedger()


def belief_sampler() -> BeliefSampler:
    """M2's module has a matching draw() function, so the module itself fulfils the protocol."""
    sampler: BeliefSampler = import_module("ct_belief.sampling")
    return sampler


async def record_evidence(evidence: EvidenceIn, db: AsyncConnection, user: Any) -> None:
    """M1's public function, inside our transaction: the sample and its evidence are stored together or not at all."""
    function = _teammate("app.domains.channels.ingest", "record_evidence", "M1")
    async with AsyncSession(bind=db, expire_on_commit=False) as session:
        await function(evidence, session=session, principal=user)
        await session.flush()  # M1 adds its evidence.added event last and leaves saving to the caller


def sample_to_vote() -> Callable[..., Any]:
    function: Callable[..., Any] = _teammate("ct_belief.evidence_map", "sample_to_vote", "M2")
    return function


def _teammate(module: str, name: str, owner: str) -> Any:
    try:
        return getattr(import_module(module), name)
    except (ModuleNotFoundError, AttributeError) as e:
        raise NotReady(f"{owner}'s {module}.{name}") from e


Publish = Callable[[EventName, dict[str, Any]], Awaitable[Any]]


def publisher() -> Publish:
    return publish
