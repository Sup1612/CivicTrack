"""OWNER: M1. Ticket service: every state change goes through `transition()`, which
  1. locks the row (SELECT ... FOR UPDATE on PostgreSQL) and relies on the optimistic `version` column,
  2. applies the pure state machine (state_machine.apply),
  3. writes exactly one ticket_events row (unique (ticket_id, event_key) -> replays are no-ops),
  4. writes exactly one `ticket.state_changed` outbox event (+ claimed_fixed / reassigned where applicable),
  5. appends terminal closures to the ledger (kind=ticket_closure)."""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from civictrack_contracts import DelayCause, FaultCode, TicketOut, TicketState
from civictrack_contracts.events import EventName
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.db import is_postgres, utcnow
from app.core.events import emit
from app.core.foreign_reads import asset_contexts, asset_p_good
from app.core.ledger_repo import DbLedger
from app.core.telemetry import TRANSITIONS
from app.domains.registry.models import Asset, Technician
from app.domains.ticketing import sla
from app.domains.ticketing.models import Ticket, TicketEvent
from app.domains.ticketing.priority import compute_priority, haversine_m, load_config
from app.domains.ticketing.state_machine import (
    OPEN_STATES,
    TERMINAL,
    Ev,
    GuardFailed,
    IllegalTransition,
    apply,
)

__all__ = ["transition", "open_ticket", "assign", "to_out", "IllegalTransition", "GuardFailed", "TicketNotFound",
           "open_ticket_for_asset", "refresh_priority", "apply_verification_decision", "expire_window"]

OPEN_STATE_VALUES = [s.value for s in OPEN_STATES]


class TicketNotFound(LookupError):
    pass


@dataclass
class TransitionResult:
    ticket: Ticket
    from_state: str | None
    to_state: str
    replay: bool = False


async def get_for_update(s: AsyncSession, ticket_id: uuid.UUID) -> Ticket:
    q = select(Ticket).where(Ticket.id == ticket_id)
    if is_postgres(s):
        q = q.with_for_update()
    t = (await s.execute(q)).scalar_one_or_none()
    if t is None:
        raise TicketNotFound(str(ticket_id))
    return t


async def _next_seq(s: AsyncSession, ticket_id: uuid.UUID) -> int:
    return int((await s.execute(select(func.coalesce(func.max(TicketEvent.seq), 0))
                                .where(TicketEvent.ticket_id == ticket_id))).scalar() or 0) + 1


async def _event_exists(s: AsyncSession, ticket_id: uuid.UUID, key: str) -> bool:
    return (await s.execute(select(TicketEvent.id).where(TicketEvent.ticket_id == ticket_id,
                                                         TicketEvent.event_key == key))).first() is not None


async def record_event(s: AsyncSession, t: Ticket, kind: str, frm: str | None, to: str, *, actor: str | None,
                       reason: str | None = None, payload: dict[str, Any] | None = None,
                       event_key: str | None = None, now: datetime | None = None) -> TicketEvent:
    seq = await _next_seq(s, t.id)
    ev = TicketEvent(ticket_id=t.id, seq=seq, event_key=event_key or f"{kind}:{seq}", kind=kind, from_state=frm,
                     to_state=to, actor=actor, reason=reason, payload=payload or {}, at=now or utcnow())
    s.add(ev)
    await s.flush()
    return ev


async def transition(s: AsyncSession, t: Ticket, ev: Ev, *, actor: str | None, now: datetime | None = None,
                     reason: str | None = None, event_key: str | None = None, payload: dict[str, Any] | None = None,
                     **kw: Any) -> TransitionResult:
    now = now or utcnow()
    if event_key and await _event_exists(s, t.id, event_key):
        return TransitionResult(t, t.state, t.state, replay=True)
    frm, to = apply(t, ev, now, window_h=float(settings.verification_window_h), **kw)
    frm_v = frm.value if frm is not None else None
    await record_event(s, t, ev.value, frm_v, to.value, actor=actor, reason=reason, payload=payload,
                       event_key=event_key, now=now)
    if ev != Ev.REASSIGN:
        TRANSITIONS.labels(frm_v or "none", to.value).inc()
        await emit(s, EventName.TICKET_STATE_CHANGED,
                   {"ticket_id": str(t.id), "from_state": frm_v, "to_state": to.value, "asset_id": str(t.asset_id),
                    "panchayat_id": t.panchayat_id, "block_id": t.block_id, "district_id": t.district_id,
                    "escalation_level": t.escalation_level, "at": now.isoformat()},
                   aggregate_id=str(t.id))
    if to in TERMINAL:
        await _ledger_closure(s, t, payload or {})
    return TransitionResult(t, frm_v, to.value)


async def _ledger_closure(s: AsyncSession, t: Ticket, decision: dict[str, Any]) -> None:
    from app.domains.channels.models import Evidence

    hashes = (await s.execute(select(Evidence.hash).where(Evidence.ticket_id == t.id)
                              .order_by(Evidence.received_at))).scalars().all()
    entry = await DbLedger(s).append("ticket_closure", str(t.id), {
        "ticket_id": str(t.id), "asset_id": str(t.asset_id), "outcome": t.state, "fault_code": t.fault_code,
        "opened_at": t.opened_at.isoformat(), "closed_at": t.closed_at.isoformat() if t.closed_at else None,
        "claimed_by_technician_id": str(t.claimed_by_technician_id) if t.claimed_by_technician_id else None,
        "escalation_level": t.escalation_level, "sla_deadline": t.sla_deadline.isoformat(),
        "paused_h": round(float(t.paused_h or 0), 4), "decision": decision, "evidence_hashes": list(hashes),
    })
    t.closure_ledger_seq = entry.seq


# --------------------------------------------------------------------------------------------- priority
async def nearest_working_alt_m(s: AsyncSession, asset: Asset) -> float | None:
    """Distance to nearest asset of the same class believed working (p_good >= 0.8). No belief => working."""
    cfg = load_config()
    if is_postgres(s):
        from sqlalchemy import text

        q = text(
            "SELECT ST_Distance(a.geom::geography, b.geom::geography) FROM assets a JOIN assets b "
            "ON b.asset_class = a.asset_class AND b.id <> a.id "
            "LEFT JOIN belief_states bs ON bs.object_kind = 'asset' AND bs.object_id = b.id::text "
            "WHERE a.id = :id AND COALESCE(bs.p_good, 1.0) >= :thr "
            "AND NOT EXISTS (SELECT 1 FROM tickets t WHERE t.asset_id = b.id AND t.state = ANY(:open)) "
            "ORDER BY a.geom <-> b.geom LIMIT 1"
        )
        r = (await s.execute(q, {"id": asset.id, "thr": cfg.p("working_p_good"), "open": OPEN_STATE_VALUES})).first()
        return float(r[0]) if r else None
    # portable fallback: same block candidates
    rows = (await s.execute(select(Asset).where(Asset.asset_class == asset.asset_class, Asset.id != asset.id,
                                                Asset.block_id == asset.block_id))).scalars().all()
    if not rows:
        return None
    broken = set((await s.execute(select(Ticket.asset_id).where(Ticket.state.in_(OPEN_STATE_VALUES)))).scalars())
    beliefs = await asset_p_good(s, [r.id for r in rows])
    best: float | None = None
    for b in rows:
        if b.id in broken or beliefs.get(str(b.id), 1.0) < cfg.p("working_p_good"):
            continue
        d = haversine_m(asset.lon, asset.lat, b.lon, b.lat)
        best = d if best is None or d < best else best
    return best


async def refresh_priority(s: AsyncSession, t: Ticket, asset: Asset | None = None,
                           now: datetime | None = None) -> float:
    now = now or utcnow()
    asset = asset or await s.get(Asset, t.asset_id)
    assert asset is not None
    ctx = (await asset_contexts(s, [asset.id])).get(asset.id)
    slack_h = (sla.effective_deadline(t, now) - now).total_seconds() / 3600.0
    t.priority = compute_priority(fault_code=t.fault_code, pop_served=ctx.pop_served if ctx else None,
                                  downtime_h=(now - t.opened_at).total_seconds() / 3600.0,
                                  dist_to_alt_m=await nearest_working_alt_m(s, asset), sla_slack_h=slack_h)
    return t.priority


# --------------------------------------------------------------------------------------------- operations
async def open_ticket_for_asset(s: AsyncSession, asset_id: uuid.UUID) -> Ticket | None:
    q = select(Ticket).where(Ticket.asset_id == asset_id, Ticket.state.in_(OPEN_STATE_VALUES)) \
        .order_by(Ticket.opened_at.desc()).limit(1)
    if is_postgres(s):
        q = q.with_for_update()
    return (await s.execute(q)).scalar_one_or_none()


async def open_ticket(s: AsyncSession, asset: Asset, fault_code: FaultCode | str, *, actor: str | None,
                      reporter_rater_id: uuid.UUID | None = None, now: datetime | None = None,
                      auto_triage: bool = True) -> Ticket:
    """REPORTED, then (same transaction) TRIAGED once fault/severity/priority are known (IT-01: <= 5 s)."""
    now = now or utcnow()
    cfg = load_config()
    fc = FaultCode(fault_code) if fault_code in FaultCode.__members__.values() else FaultCode.OTHER
    t = Ticket(id=uuid.uuid4(), asset_id=asset.id, district_id=asset.district_id, block_id=asset.block_id,
               panchayat_id=asset.panchayat_id, state=None, fault_code=fc.value, severity=cfg.severity(fc.value),
               priority=0.0, reporter_rater_id=reporter_rater_id, escalation_level=0, paused_h=0.0,
               delay_cause="none", delay_hours_by_cause={}, overdue=False, version=1, opened_at=now,
               sla_deadline=sla.initial_deadline(now, cfg.severity(fc.value)))
    s.add(t)
    await transition(s, t, Ev.OPEN, actor=actor, now=now)
    await s.flush()
    await emit(s, EventName.TICKET_OPENED, {"ticket_id": str(t.id), "asset_id": str(asset.id),
                                            "fault_code": t.fault_code, "panchayat_id": t.panchayat_id},
               aggregate_id=str(t.id))
    await refresh_priority(s, t, asset, now)
    if auto_triage:
        await transition(s, t, Ev.TRIAGE, actor="system:auto_triage", now=now,
                         payload={"fault_code": t.fault_code, "severity": t.severity, "priority": t.priority})
    return t


async def open_jobs(s: AsyncSession, technician_id: uuid.UUID) -> int:
    return int((await s.execute(select(func.count()).select_from(Ticket).where(
        Ticket.assigned_technician_id == technician_id,
        Ticket.state.in_([TicketState.ASSIGNED.value, TicketState.IN_REPAIR.value])))).scalar() or 0)


async def assign(s: AsyncSession, t: Ticket, technician_id: uuid.UUID, *, actor: str | None,
                 now: datetime | None = None, reason: str | None = None,
                 event_key: str | None = None) -> TransitionResult:
    tech = await s.get(Technician, technician_id)
    if tech is None or not tech.active:
        raise GuardFailed(t.state, Ev.ASSIGN, "unknown or inactive technician")
    cap = await open_jobs(s, technician_id) < tech.capacity
    if t.state == TicketState.ASSIGNED.value:
        prev = t.assigned_technician_id
        r = await transition(s, t, Ev.REASSIGN, actor=actor, now=now, reason=reason, technician_id=technician_id,
                             has_capacity=cap, event_key=event_key,
                             payload={"from_technician_id": str(prev) if prev else None,
                                      "to_technician_id": str(technician_id)})
        if not r.replay:
            await emit(s, EventName.TICKET_REASSIGNED, {"ticket_id": str(t.id),
                                                        "from_technician_id": str(prev) if prev else None,
                                                        "to_technician_id": str(technician_id)},
                       aggregate_id=str(t.id))
        return r
    ev = Ev.REOPEN_ASSIGN if t.state == TicketState.REOPENED.value else Ev.ASSIGN
    return await transition(s, t, ev, actor=actor, now=now, reason=reason, technician_id=technician_id,
                            has_capacity=cap, event_key=event_key, payload={"technician_id": str(technician_id)})


async def escalated_assignee(s: AsyncSession, t: Ticket) -> uuid.UUID | None:
    """After a reopen: prefer the closest *other* technician with capacity; fall back to the previous one."""
    asset = await s.get(Asset, t.asset_id)
    techs = (await s.execute(select(Technician).where(Technician.active.is_(True)))).scalars().all()
    best: tuple[float, uuid.UUID] | None = None
    for k in techs:
        if k.id == t.claimed_by_technician_id or await open_jobs(s, k.id) >= k.capacity:
            continue
        d = haversine_m(k.home_lon, k.home_lat, asset.lon, asset.lat) if asset else 0.0
        if best is None or d < best[0]:
            best = (d, k.id)
    return best[1] if best else t.claimed_by_technician_id


async def apply_verification_decision(s: AsyncSession, t: Ticket, action: str, decision: dict[str, Any], *,
                                      event_key: str, now: datetime | None = None) -> TransitionResult | None:
    """Consumer of verification.decided. request_more -> no transition. Ignored unless VERIFYING."""
    if t.state != TicketState.VERIFYING.value or action == "request_more":
        return None
    if action == "close_verified":
        return await transition(s, t, Ev.VERIFY_CLOSE, actor="m2:verification", now=now, event_key=event_key,
                                payload=decision)
    if action == "reopen_escalate":
        r = await transition(s, t, Ev.VERIFY_REOPEN, actor="m2:verification", now=now, event_key=event_key,
                             payload=decision)
        if not r.replay:
            tech = await escalated_assignee(s, t)
            if tech is not None:
                await assign(s, t, tech, actor="system:escalation", now=now,
                             reason=f"reopened, escalation level {t.escalation_level}")
        return r
    return None


async def expire_window(s: AsyncSession, t: Ticket, now: datetime | None = None) -> TransitionResult | None:
    now = now or utcnow()
    if t.state != TicketState.VERIFYING.value or t.window_ends_at is None or now < t.window_ends_at:
        return None
    return await transition(s, t, Ev.WINDOW_EXPIRE, actor="system:window", now=now,
                            event_key=f"window_expire:{t.id}", payload={"reason": "no decision within window"})


async def escalate_overdue(s: AsyncSession, t: Ticket, now: datetime) -> bool:
    """SLA scan: mark overdue and climb one escalation level per missed stage deadline (non-state event)."""
    was = t.overdue
    t.overdue = sla.is_overdue(t, now)
    if t.overdue and not was and t.escalation_level < sla.MAX_ESCALATION:
        t.escalation_level += 1
        await record_event(s, t, "escalate", t.state, t.state, actor="system:sla_scan",
                           reason=f"overdue in stage {t.stage}",
                           payload={"level": t.escalation_level, "to": sla.ESCALATION_ROLE[t.escalation_level]},
                           now=now)
        return True
    return False


def window_end(now: datetime) -> datetime:
    return now + timedelta(hours=settings.verification_window_h)


def to_out(t: Ticket, p_good: float | None = None) -> TicketOut:
    return TicketOut(id=t.id, asset_id=t.asset_id, state=TicketState(t.state), fault_code=FaultCode(t.fault_code),
                     severity=t.severity, priority=t.priority, opened_at=t.opened_at, sla_deadline=t.sla_deadline,
                     escalation_level=t.escalation_level, delay_cause=DelayCause(t.delay_cause),
                     assigned_technician_id=t.assigned_technician_id, p_good=p_good)
