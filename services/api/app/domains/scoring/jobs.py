"""OWNER: M2. tech_score_job (nightly)."""
from __future__ import annotations

import asyncio
from typing import Any

try:
    from celery import shared_task
except ImportError:
    def shared_task(*_a: Any, **_k: Any):
        return lambda fn: fn

from app.core.db import session_scope
from app.domains.verification.deps import default_publish, now_utc
from app.domains.verification.service import Ctx

from . import service

BEAT_SCHEDULE = {"m2-tech-scores": {"task": "app.domains.scoring.jobs.tech_score_job", "schedule": 24 * 3600}}


@shared_task(name="app.domains.scoring.jobs.tech_score_job")
def tech_score_job() -> dict[str, Any]:
    async def go():
        async with session_scope() as s:
            return await service.refit_scores(Ctx(s, default_publish, now_utc()))
    return asyncio.run(go())
