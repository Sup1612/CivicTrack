"""OWNER: M1. Celery app. Auto-discovers app/domains/*/jobs.py so M2/M3 register work without touching this file:
  - every module-level callable named `*_job` (sync or async) becomes task "<domain>.<name>"
  - each jobs.py may declare BEAT_SCHEDULE = {"name": {"task": "<domain>.<name>_job", "schedule": seconds}}
Run: celery -A app.workers.celery_app worker -l info   /   celery -A app.workers.celery_app beat -l info"""
from __future__ import annotations

import asyncio
import importlib
import inspect
import pkgutil
from collections.abc import Callable
from typing import Any

from celery import Celery

from app import domains
from app.core.config import settings

celery = Celery("civictrack", broker=settings.redis_url, backend=settings.redis_url)
celery.conf.update(task_acks_late=True, worker_prefetch_multiplier=1, timezone="UTC", task_track_started=True)


def _wrap(fn: Callable[..., Any]) -> Callable[..., Any]:
    if not inspect.iscoroutinefunction(fn):
        return fn

    def run(*a: Any, **kw: Any) -> Any:
        from app.core.db import init_engine

        init_engine()  # fresh engine per task: asyncio.run creates a new loop each time
        return asyncio.run(fn(*a, **kw))

    run.__name__, run.__doc__ = fn.__name__, fn.__doc__
    return run


def discover() -> dict[str, Any]:
    schedule: dict[str, Any] = {}
    for m in pkgutil.iter_modules(domains.__path__):
        name = f"app.domains.{m.name}.jobs"
        try:
            mod = importlib.import_module(name)
        except ModuleNotFoundError as e:
            if e.name != name:
                raise
            continue
        for attr, fn in vars(mod).items():
            if attr.endswith("_job") and callable(fn) and getattr(fn, "__module__", "") == name:
                celery.task(name=f"{m.name}.{attr}")(_wrap(fn))
        schedule.update(getattr(mod, "BEAT_SCHEDULE", {}) or {})
    celery.conf.beat_schedule = schedule
    return schedule


discover()
