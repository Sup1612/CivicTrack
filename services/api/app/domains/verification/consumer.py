"""OWNER: M2. Stream handlers (group cg.m2). All idempotent; discovered by app.workers.run_consumers."""
from __future__ import annotations

from typing import Any

from civictrack_contracts.enums import BeliefObjectKind
from civictrack_contracts.events import EventName

from app.core.db import session_scope
from app.core.events import on_event

from . import service
from .deps import default_publish, now_utc


async def _run(fn, payload: dict[str, Any]) -> None:
    async with session_scope() as s:
        await fn(service.Ctx(s, default_publish, now_utc()), payload)


@on_event("m2", EventName.EVIDENCE_ADDED)
async def on_evidence_added(payload: dict[str, Any]) -> None:
    async with session_scope() as s:
        await service.process_evidence(service.Ctx(s, default_publish, now_utc()), str(payload["evidence_id"]))


@on_event("m2", EventName.TICKET_CLAIMED_FIXED)
async def on_claimed_fixed(payload: dict[str, Any]) -> None:
    await _run(service.on_claimed_fixed, payload)


@on_event("m2", EventName.TICKET_STATE_CHANGED)
async def on_state_changed(payload: dict[str, Any]) -> None:
    await _run(service.on_state_changed, payload)


@on_event("m2", EventName.VOLUNTEER_TASK_COMPLETED)
async def on_task_completed(payload: dict[str, Any]) -> None:
    kind = payload.get("kind")
    if kind == "closure_audit":                      # audit results arrive via audit.recorded
        return
    async with session_scope() as s:
        ctx = service.Ctx(s, default_publish, now_utc())
        tk = payload["target_kind"]
        if tk == "asset":
            await service.refresh_asset_belief(ctx, str(payload["target_id"]))
        elif tk in ("edge", "cell"):
            await service.refresh_target_belief(ctx, BeliefObjectKind(tk), str(payload["target_id"]))
