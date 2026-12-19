"""OWNER: M1. Stream handlers for consumer group cg.m1. Every handler is idempotent:
  - the event loop dedupes on event_id (processed_events),
  - transitions use event_key = "<event>:<event_id>" (unique per ticket) and check the current state,
  - task inserts are keyed by audit_id / task_id."""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from civictrack_contracts import TaskKind, TicketState
from civictrack_contracts.events import EventName
from sqlalchemy import select

from app.core.db import sessionmaker
from app.core.events import current_event, kick_relay, on_event
from app.domains.channels.solicitation import create_task, deliver
from app.domains.ticketing import service
from app.domains.ticketing.models import Ticket


def _eid() -> str:
    try:
        return str(current_event.get().get("event_id") or uuid.uuid4())
    except LookupError:
        return str(uuid.uuid4())


@on_event("m1", EventName.VERIFICATION_DECIDED)
async def on_verification_decided(p: dict[str, Any]) -> None:
    async with sessionmaker()() as s:
        try:
            t = await service.get_for_update(s, uuid.UUID(str(p["ticket_id"])))
        except service.TicketNotFound:
            return
        await service.apply_verification_decision(
            s, t, str(p["action"]),
            {"action": p["action"], "p_good": p.get("p_good"), "n_effective_votes": p.get("n_effective_votes"),
             "reason": p.get("reason")},
            event_key=f"verification.decided:{_eid()}")
        await s.commit()
    await kick_relay()


@on_event("m1", EventName.SOLICITATION_RANKED)
async def on_solicitation_ranked(p: dict[str, Any]) -> None:
    async with sessionmaker()() as s:
        t = await s.get(Ticket, uuid.UUID(str(p["ticket_id"])))
        if t is None or t.state != TicketState.VERIFYING.value:
            return
        await deliver(s, t.id, list(p.get("targets") or []), source_event_id=_eid())
        await s.commit()


@on_event("m1", EventName.AUDIT_SAMPLED)
async def on_audit_sampled(p: dict[str, Any]) -> None:
    async with sessionmaker()() as s:
        from app.domains.registry.models import Asset

        tid = uuid.UUID(str(p["ticket_id"]))
        t = await s.get(Ticket, tid)
        a = await s.get(Asset, t.asset_id) if t else None
        await create_task(s, kind=TaskKind.CLOSURE_AUDIT, target_kind="asset",
                          target_id=str(t.asset_id) if t else str(tid), lon=a.lon if a else None,
                          lat=a.lat if a else None, audit_id=uuid.UUID(str(p["audit_id"])), ticket_id=tid,
                          source_event_id=_eid())
        await s.commit()


@on_event("m1", EventName.VOI_TASKS_PROPOSED)
async def on_voi_tasks(p: dict[str, Any]) -> None:
    did = uuid.UUID(str(p["decision_id"])) if p.get("decision_id") else None
    async with sessionmaker()() as s:
        for task in p.get("tasks") or []:
            geom = task.get("geom") or {}
            kind = TaskKind(task["kind"])
            if kind == TaskKind.CLOSURE_AUDIT:  # closure audits come only from M2's random sampler
                continue
            due = task.get("due_at")
            await create_task(s, kind=kind, target_kind=str(task["target_kind"]), target_id=str(task["target_id"]),
                              lon=geom.get("lon"), lat=geom.get("lat"), value_score=float(task.get("value_score", 0)),
                              cost_est_inr=int(task.get("cost_est_inr", 0)), decision_id=did,
                              due_at=datetime.fromisoformat(due.replace("Z", "+00:00")) if due else None,
                              task_id=uuid.UUID(str(task["task_id"])) if task.get("task_id") else None,
                              source_event_id=_eid())
        await s.commit()


@on_event("m1", EventName.REACHABILITY_UPDATED)
async def on_reachability_updated(p: dict[str, Any]) -> None:
    """pop_served changed -> refresh priority of open tickets on those assets (SSE forwards the event itself)."""
    ids = [uuid.UUID(str(a)) for a in (p.get("asset_ids") or [])][:5000]
    if not ids:
        return
    async with sessionmaker()() as s:
        rows = (await s.execute(select(Ticket).where(Ticket.asset_id.in_(ids),
                                                     Ticket.state.in_(service.OPEN_STATE_VALUES)))).scalars().all()
        for t in rows:
            await service.refresh_priority(s, t)
        await s.commit()


@on_event("m1", EventName.CERTIFICATE_PUBLISHED)
async def on_certificate(p: dict[str, Any]) -> None:
    """Nothing to persist (M2 owns certificates); SSE forwards it. Registered so the contract is honoured."""
    return None


@on_event("m1", EventName.DECISION_CREATED)
async def on_decision(p: dict[str, Any]) -> None:
    """Decision cards live in M3's table and the ledger; SSE forwards the event."""
    return None
