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
from fastapi import Header, HTTPException

log = logging.getLogger("ct.m2")
Publisher = Callable[[Any, dict[str, Any]], Awaitable[Any]]


@dataclass(frozen=True)
class Principal:
    subject: str
    role: Role


def now_utc() -> datetime:
    return datetime.now(UTC)


async def get_principal(x_dev_role: str | None = Header(default=None), x_dev_subject: str | None = Header(default=None)) -> Principal:
    """Uses M1's `app.core.security.get_current_principal` when it exists. Until then: dev headers, ONLY when CT_ENV=dev."""
    try:
        from app.core.security import get_current_principal  # type: ignore[import-not-found]
        p = await get_current_principal()
        return Principal(subject=str(p.subject), role=Role(p.role))
    except ImportError:
        if os.environ.get("CT_ENV", "dev") != "dev" or not x_dev_role:
            raise HTTPException(status_code=401, detail="authentication required") from None
        return Principal(subject=x_dev_subject or "dev", role=Role(x_dev_role))


def require(*roles: Role):
    """Route dependency factory: Depends(require(Role.ADMIN, Role.AUDITOR))."""
    from fastapi import Depends

    async def dep(p: Principal = Depends(get_principal)) -> Principal:
        if p.role not in roles:
            raise HTTPException(status_code=403, detail=f"role {p.role.value} not allowed")
        return p
    return dep


_FAKE_LEDGER: FakeLedger | None = None


def get_ledger() -> Ledger:
    """M1's `app.core.ledger_repo.PgLedger` when available; otherwise an in-process fake (WARNING: not durable)."""
    global _FAKE_LEDGER
    try:
        from app.core.ledger_repo import PgLedger  # type: ignore[import-not-found]
        return PgLedger()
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
