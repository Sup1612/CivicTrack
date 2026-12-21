"""OWNER: M2. Dependencies shared by M2's three domains (verification, audit, scoring): principal, ledger, publisher, clock.
Falls back gracefully while M1's pieces (security, ledger_repo) are not delivered yet; the fallbacks are loud in logs."""
from __future__ import annotations

import logging
import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from civictrack_contracts.enums import Role
from civictrack_contracts.fakes import FakeLedger
from civictrack_contracts.interfaces import Ledger
from fastapi import Depends, Header, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

log = logging.getLogger("ct.m2")
Publisher = Callable[[Any, dict[str, Any]], Awaitable[Any]]


@dataclass(frozen=True)
class Principal:
    subject: str
    role: Role


def now_utc() -> datetime:
    return datetime.now(UTC)


_bearer = HTTPBearer(auto_error=False)


async def get_principal(request: Request, cred: HTTPAuthorizationCredentials | None = Depends(_bearer),
                        x_dev_role: str | None = Header(default=None), x_dev_subject: str | None = Header(default=None)) -> Principal:
    """M1's JWT auth (`app.core.security.current_principal`) whenever a bearer token is sent.
    Without a token: dev headers, ONLY when CT_ENV=dev."""
    if cred is not None or request.query_params.get("access_token"):
        from app.core.security import current_principal
        p = await current_principal(request, cred)
        return Principal(subject=str(p.sub), role=Role(p.role))
    if os.environ.get("CT_ENV", "dev") != "dev" or not x_dev_role:
        raise HTTPException(status_code=401, detail="authentication required")
    return Principal(subject=x_dev_subject or "dev", role=Role(x_dev_role))


def require(*roles: Role):
    """Route dependency factory: Depends(require(Role.ADMIN, Role.AUDITOR))."""
    async def dep(p: Principal = Depends(get_principal)) -> Principal:
        if p.role not in roles:
            raise HTTPException(status_code=403, detail=f"role {p.role.value} not allowed")
        return p
    return dep


_FAKE_LEDGER: FakeLedger | None = None


class _M1Ledger:
    """M1's hash-chained ledger (`app.core.ledger_repo.ledger_session`); each call is its own transaction."""

    async def append(self, kind: str, ref_id: str, payload: dict[str, Any]) -> Any:
        from app.core.ledger_repo import ledger_session
        async with ledger_session() as ledger:
            return await ledger.append(kind, ref_id, payload)

    async def verify_chain(self, start_seq: int = 0, end_seq: int | None = None) -> bool:
        from app.core.ledger_repo import ledger_session
        async with ledger_session() as ledger:
            return bool(await ledger.verify_chain(start_seq, end_seq))


def get_ledger() -> Ledger:
    """M1's durable ledger when available; otherwise an in-process fake (WARNING: not durable)."""
    global _FAKE_LEDGER
    try:
        from app.core.ledger_repo import ledger_session  # noqa: F401
        return _M1Ledger()
    except ImportError:
        if _FAKE_LEDGER is None:
            log.warning("M1 ledger_repo not available: using in-process FakeLedger (NOT durable)")
            _FAKE_LEDGER = FakeLedger()
        return _FAKE_LEDGER


async def default_publish(name: Any, payload: dict[str, Any]) -> Any:
    from app.core.events import publish
    return await publish(name, payload)


def get_publisher() -> Publisher:
    """FastAPI dependency (override in tests)."""
    return default_publish
