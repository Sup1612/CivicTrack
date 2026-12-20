"""OWNER: M2. Celery jobs (always `*_job`). M1's celery_app auto-discovers this module and merges BEAT_SCHEDULE."""
from __future__ import annotations

import asyncio
from typing import Any

try:
    from celery import shared_task
except ImportError:  # unit-test / minimal envs without celery
    def shared_task(*_a: Any, **_k: Any):
        return lambda fn: fn

from app.core.db import session_scope

from . import service
from .deps import default_publish, now_utc

BEAT_SCHEDULE = {
    "m2-reliability-refit": {"task": "app.domains.verification.jobs.reliability_refit_job", "schedule": 24 * 3600},
    "m2-hazard-refit": {"task": "app.domains.verification.jobs.hazard_refit_job", "schedule": 7 * 24 * 3600},
}


async def _with_ctx(fn):
    async with session_scope() as s:
        return await fn(service.Ctx(s, default_publish, now_utc()))


@shared_task(name="app.domains.verification.jobs.reliability_refit_job")
def reliability_refit_job() -> dict[str, Any]:
    return asyncio.run(_with_ctx(service.refit_reliability))


@shared_task(name="app.domains.verification.jobs.hazard_refit_job")
def hazard_refit_job() -> dict[str, Any]:
    return asyncio.run(_with_ctx(service.refit_hazards))
