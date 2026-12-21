"""OWNER: M2. audit_sample_job (daily), certificate_job (hourly)."""
from __future__ import annotations

import asyncio
from typing import Any

try:
    from celery import shared_task
except ImportError:
    def shared_task(*_a: Any, **_k: Any):
        return lambda fn: fn

from app.core.db import session_scope
from app.domains.verification.deps import default_publish, get_ledger, now_utc
from app.domains.verification.service import Ctx

from . import service

BEAT_SCHEDULE = {
    "m2-audit-sample": {"task": "app.domains.audit.jobs.audit_sample_job", "schedule": 24 * 3600},
    "m2-certificates": {"task": "app.domains.audit.jobs.certificate_job", "schedule": 3600},
}


@shared_task(name="app.domains.audit.jobs.audit_sample_job")
def audit_sample_job() -> dict[str, Any]:
    async def go():
        async with session_scope() as s:
            return await service.run_audit_sampling(Ctx(s, default_publish, now_utc()), get_ledger())
    return asyncio.run(go())


@shared_task(name="app.domains.audit.jobs.certificate_job")
def certificate_job() -> int:
    async def go():
        async with session_scope() as s:
            return await service.recompute_all(Ctx(s, default_publish, now_utc()), get_ledger())
    return asyncio.run(go())
