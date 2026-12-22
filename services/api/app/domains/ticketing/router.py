"""OWNER: M1. Domain: ticketing. Routes: /v1/tickets*, /v1/dispatch/*, /v1/panchayats/{id}/dashboard,
/v1/districts/{id}/summary."""
from __future__ import annotations

import uuid

from civictrack_contracts import (
    Channel,
    DelayCause,
    EvidenceIn,
    EvidenceKind,
    Role,
    TicketOut,
    TicketState,
)
from civictrack_contracts.events import EventName
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session, utcnow
from app.core.events import emit, kick_relay
from app.core.foreign_reads import asset_p_good
from app.core.security import OFFICER_ROLES, STAFF_ROLES, Principal, require_roles
from app.domains.channels.ingest import BadMedia, ingest
from app.domains.registry.models import Technician
from app.domains.ticketing import service, sla
from app.domains.ticketing.dispatch_service import run_dispatch
from app.domains.ticketing.kpi import kpis
from app.domains.ticketing.models import Ticket, TicketEvent
from app.domains.ticketing.policies import POLICIES
from app.domains.ticketing.priority import load_config
from app.domains.ticketing.schemas import (
    AssignIn,
    ClaimIn,
    ClaimOut,
    DelayIn,
    DispatchRunOut,
    KpiOut,
    SlaOut,
    TicketEventOut,
    TicketPage,
    TriageIn,
)
from app.domains.ticketing.state_machine import (
    OPEN_STATES,
    PAUSABLE_STATES,
    Ev,
    GuardFailed,
    IllegalTransition,
)

router = APIRouter()
tickets_r = APIRouter(prefix="/tickets", tags=["ticketing"])
dispatch_r = APIRouter(prefix="/dispatch", tags=["ticketing"])
dash_r = APIRouter(tags=["ticketing"])

require_dispatcher = require_roles(Role.DISPATCHER, Role.DISTRICT_OFFICER)
require_technician = require_roles(Role.TECHNICIAN)


async def _ticket(s: AsyncSession, ticket_id: uuid.UUID, lock: bool = False) -> Ticket:
    try:
        return await service.get_for_update(s, ticket_id) if lock else await _get(s, ticket_id)
    except service.TicketNotFound as e:
        raise HTTPException(404, "ticket not found") from e


async def _get(s: AsyncSession, ticket_id: uuid.UUID) -> Ticket:
    t = await s.get(Ticket, ticket_id)
    if t is None:
        raise service.TicketNotFound(str(ticket_id))
    return t


async def _out(s: AsyncSession, t: Ticket) -> TicketOut:
    pg = await asset_p_good(s, [t.asset_id])
    return service.to_out(t, pg.get(str(t.asset_id)))


async def _technician_for(s: AsyncSession, p: Principal) -> Technician:
    k = (await s.execute(select(Technician).where(Technician.user_id == p.id))).scalar_one_or_none()
    if k is None:
        raise HTTPException(403, "no technician profile for this user")
    return k


def _illegal(e: IllegalTransition) -> HTTPException:
    return HTTPException(422 if isinstance(e, GuardFailed) else 409, str(e))


# ============================================================================================ tickets
@tickets_r.get("", response_model=TicketPage)
async def list_tickets(state: list[TicketState] | None = Query(None), panchayat_id: str | None = None,
                       block_id: str | None = None, district_id: str | None = None, asset_id: uuid.UUID | None = None,
                       overdue: bool | None = None, open_only: bool = False,
                       assigned_technician_id: uuid.UUID | None = None, limit: int = Query(100, ge=1, le=1000),
                       offset: int = Query(0, ge=0), p: Principal = Depends(require_roles(*STAFF_ROLES)),
                       s: AsyncSession = Depends(get_session)) -> TicketPage:
    q = select(Ticket)
    if p.role == Role.PANCHAYAT_OFFICER and p.panchayat_id:
        q = q.where(Ticket.panchayat_id == p.panchayat_id)
    if state:
        q = q.where(Ticket.state.in_([x.value for x in state]))
    if open_only:
        q = q.where(Ticket.state.in_([x.value for x in OPEN_STATES]))
    for col, val in ((Ticket.panchayat_id, panchayat_id), (Ticket.block_id, block_id),
                     (Ticket.district_id, district_id), (Ticket.asset_id, asset_id),
                     (Ticket.assigned_technician_id, assigned_technician_id), (Ticket.overdue, overdue)):
        if val is not None:
            q = q.where(col == val)
    total = (await s.execute(select(func.count()).select_from(q.subquery()))).scalar() or 0
    rows = list((await s.execute(q.order_by(Ticket.priority.desc(), Ticket.opened_at).limit(limit).offset(offset)))
                .scalars())
    pg = await asset_p_good(s, list({t.asset_id for t in rows}))
    return TicketPage(items=[service.to_out(t, pg.get(str(t.asset_id))) for t in rows], total=int(total),
                      limit=limit, offset=offset)


@tickets_r.get("/{ticket_id}", response_model=TicketOut)
async def get_ticket(ticket_id: uuid.UUID, _: Principal = Depends(require_roles(*STAFF_ROLES)),
                     s: AsyncSession = Depends(get_session)) -> TicketOut:
    return await _out(s, await _ticket(s, ticket_id))


@tickets_r.get("/{ticket_id}/events", response_model=list[TicketEventOut])
async def ticket_events(ticket_id: uuid.UUID, _: Principal = Depends(require_roles(*STAFF_ROLES)),
                        s: AsyncSession = Depends(get_session)) -> list[TicketEventOut]:
    await _ticket(s, ticket_id)
    rows = (await s.execute(select(TicketEvent).where(TicketEvent.ticket_id == ticket_id).order_by(TicketEvent.seq)))
    return [TicketEventOut(seq=e.seq, kind=e.kind, from_state=e.from_state, to_state=e.to_state, actor=e.actor,
                           reason=e.reason, payload=e.payload or {}, at=e.at) for e in rows.scalars()]


@tickets_r.get("/{ticket_id}/sla", response_model=SlaOut)
async def ticket_sla(ticket_id: uuid.UUID, _: Principal = Depends(require_roles(*STAFF_ROLES)),
                     s: AsyncSession = Depends(get_session)) -> SlaOut:
    t = await _ticket(s, ticket_id)
    now = utcnow()
    return SlaOut(ticket_id=t.id, stage=t.stage, sla_deadline=t.sla_deadline,
                  effective_deadline=sla.effective_deadline(t, now), stage_deadline=t.stage_deadline,
                  effective_stage_deadline=sla.effective_stage_deadline(t, now),
                  paused_h=round(sla.total_paused_h(t, now), 4), pausing_now=t.delay_started_at is not None,
                  delay_cause=DelayCause(t.delay_cause), delay_reason=t.delay_reason, overdue=sla.is_overdue(t, now),
                  escalation_level=t.escalation_level, window_ends_at=t.window_ends_at)


@tickets_r.post("/{ticket_id}/triage", response_model=TicketOut, summary="Manual (re-)triage of a REPORTED ticket")
async def triage(ticket_id: uuid.UUID, body: TriageIn, p: Principal = Depends(require_dispatcher),
                 s: AsyncSession = Depends(get_session)) -> TicketOut:
    t = await _ticket(s, ticket_id, lock=True)
    t.fault_code = body.fault_code.value
    t.severity = body.severity or load_config().severity(body.fault_code.value)
    await service.refresh_priority(s, t)
    try:
        await service.transition(s, t, Ev.TRIAGE, actor=p.actor, payload={"fault_code": t.fault_code,
                                                                          "severity": t.severity})
    except IllegalTransition as e:
        raise _illegal(e) from e
    await s.commit()
    await kick_relay()
    return await _out(s, t)


@tickets_r.post("/{ticket_id}/assign", response_model=TicketOut, summary="Assign (TRIAGED) or reassign (ASSIGNED)")
async def assign(ticket_id: uuid.UUID, body: AssignIn, p: Principal = Depends(require_dispatcher),
                 s: AsyncSession = Depends(get_session)) -> TicketOut:
    t = await _ticket(s, ticket_id, lock=True)
    try:
        await service.assign(s, t, body.technician_id, actor=p.actor, reason=body.reason)
    except IllegalTransition as e:
        raise _illegal(e) from e
    await s.commit()
    await kick_relay()
    return await _out(s, t)


@tickets_r.post("/{ticket_id}/accept", response_model=TicketOut)
async def accept(ticket_id: uuid.UUID, p: Principal = Depends(require_technician),
                 s: AsyncSession = Depends(get_session)) -> TicketOut:
    t = await _ticket(s, ticket_id, lock=True)
    tech_id = (await _technician_for(s, p)).id if p.role == Role.TECHNICIAN else t.assigned_technician_id
    try:
        await service.transition(s, t, Ev.ACCEPT, actor=p.actor, technician_id=tech_id)
    except IllegalTransition as e:
        raise _illegal(e) from e
    await s.commit()
    await kick_relay()
    return await _out(s, t)


@tickets_r.post("/{ticket_id}/claim-fixed", response_model=ClaimOut,
                summary="Technician proof -> CLAIMED_FIXED -> VERIFYING (same transaction)")
async def claim_fixed(ticket_id: uuid.UUID, body: ClaimIn, p: Principal = Depends(require_technician),
                      s: AsyncSession = Depends(get_session)) -> ClaimOut:
    if not body.media_ids or body.geom is None:
        raise HTTPException(422, "proof needs at least one photo (media_ids) and a geotag (geom)")
    t = await _ticket(s, ticket_id, lock=True)
    if p.role == Role.TECHNICIAN:
        tech = await _technician_for(s, p)
        if t.assigned_technician_id != tech.id:
            raise HTTPException(403, "only the assigned technician can claim")
    if t.state != TicketState.IN_REPAIR.value:
        raise HTTPException(409, f"ticket is {t.state}, claim needs IN_REPAIR")
    ev = EvidenceIn(client_event_id=body.client_event_id, kind=EvidenceKind.TECHNICIAN_PROOF, ticket_id=t.id,
                    channel=Channel.API, geom=body.geom, gps_accuracy_m=body.gps_accuracy_m, t=body.t,
                    value={"parts": body.parts, "notes": body.notes}, media_ids=body.media_ids)
    try:
        r = await ingest(s, ev, principal=p)
        if r.replay:
            raise HTTPException(409, "this proof was already submitted")
        now = utcnow()
        await service.transition(s, t, Ev.CLAIM, actor=p.actor, now=now, has_photo=True, has_geotag=True,
                                 payload={"evidence_id": str(r.evidence.id), "flags": r.evidence.flags,
                                          "media_ids": [str(m) for m in body.media_ids],
                                          "geom": body.geom.model_dump(), "gps_accuracy_m": body.gps_accuracy_m,
                                          "notes": body.notes})
        await service.transition(s, t, Ev.START_VERIFY, actor="system:auto", now=now)
    except BadMedia as e:
        await s.rollback()
        raise HTTPException(422, str(e)) from e
    except IllegalTransition as e:
        await s.rollback()
        raise _illegal(e) from e
    assert t.window_ends_at is not None
    await emit(s, EventName.TICKET_CLAIMED_FIXED, {"ticket_id": str(t.id), "asset_id": str(t.asset_id),
                                                   "technician_id": str(t.claimed_by_technician_id),
                                                   "window_ends_at": t.window_ends_at.isoformat(),
                                                   "evidence_id": str(r.evidence.id),
                                                   "reporter_rater_id": str(t.reporter_rater_id)
                                                   if t.reporter_rater_id else None},
               aggregate_id=str(t.id))
    try:
        await s.commit()
    except IntegrityError as e:
        await s.rollback()
        raise HTTPException(409, "concurrent update, retry") from e
    await kick_relay()
    return ClaimOut(ticket=await _out(s, t), evidence_id=r.evidence.id, window_ends_at=t.window_ends_at,
                    flags=r.evidence.flags)


@tickets_r.post("/{ticket_id}/delay-cause", response_model=SlaOut,
                summary="Code an external delay (PARTS|BUDGET|ACCESS|POWER pause the repair SLA); cause=none ends it")
async def delay_cause(ticket_id: uuid.UUID, body: DelayIn,
                      p: Principal = Depends(require_roles(Role.TECHNICIAN, Role.DISPATCHER, Role.DISTRICT_OFFICER)),
                      s: AsyncSession = Depends(get_session)) -> SlaOut:
    t = await _ticket(s, ticket_id, lock=True)
    if TicketState(t.state) not in PAUSABLE_STATES and body.cause != DelayCause.NONE:
        raise HTTPException(409, f"delay causes apply to ASSIGNED/IN_REPAIR tickets, not {t.state}")
    if p.role == Role.TECHNICIAN and t.assigned_technician_id != (await _technician_for(s, p)).id:
        raise HTTPException(403, "not your ticket")
    now = utcnow()
    try:
        sla.set_delay_cause(t, body.cause, body.reason, now)
    except sla.DelayCauseError as e:
        raise HTTPException(422, str(e)) from e
    await service.record_event(s, t, "delay_cause", t.state, t.state, actor=p.actor, reason=body.reason,
                               payload={"cause": body.cause.value, "paused_h": round(t.paused_h, 4)}, now=now)
    await s.commit()
    return await ticket_sla(ticket_id, p, s)


# ============================================================================================ dispatch
@dispatch_r.get("/queue", response_model=list[TicketOut], summary="Technician work queue (own) or all open work")
async def queue(p: Principal = Depends(require_roles(Role.TECHNICIAN, Role.DISPATCHER, Role.DISTRICT_OFFICER)),
                s: AsyncSession = Depends(get_session)) -> list[TicketOut]:
    q = select(Ticket).where(Ticket.state.in_([TicketState.ASSIGNED.value, TicketState.IN_REPAIR.value]))
    if p.role == Role.TECHNICIAN:
        q = q.where(Ticket.assigned_technician_id == (await _technician_for(s, p)).id)
    else:
        q = select(Ticket).where(Ticket.state.in_([TicketState.TRIAGED.value, TicketState.ASSIGNED.value,
                                                   TicketState.IN_REPAIR.value, TicketState.REOPENED.value]))
    rows = list((await s.execute(q.order_by(Ticket.priority.desc()).limit(500))).scalars())
    pg = await asset_p_good(s, list({t.asset_id for t in rows}))
    return [service.to_out(t, pg.get(str(t.asset_id))) for t in rows]


@dispatch_r.post("/run", response_model=DispatchRunOut, summary="Re-solve assignment now (normally every 15 min)")
async def dispatch_run(policy: str = Query("min_cost"), p: Principal = Depends(require_dispatcher),
                       s: AsyncSession = Depends(get_session)) -> DispatchRunOut:
    if policy not in POLICIES:
        raise HTTPException(422, f"policy must be one of {sorted(POLICIES)}")
    out = await run_dispatch(s, policy=policy, actor=p.actor)
    await s.commit()
    await kick_relay()
    return DispatchRunOut(**out)


# ============================================================================================ dashboards
@dash_r.get("/panchayats/{panchayat_id}/dashboard", response_model=KpiOut)
async def panchayat_dashboard(panchayat_id: str, p: Principal = Depends(require_roles(*OFFICER_ROLES)),
                              s: AsyncSession = Depends(get_session)) -> KpiOut:
    if p.role == Role.PANCHAYAT_OFFICER and p.panchayat_id and p.panchayat_id != panchayat_id:
        raise HTTPException(403, "other panchayat")
    k = await kpis(s, "panchayat", panchayat_id)
    if k is None:
        raise HTTPException(404, "unknown panchayat")
    return KpiOut(scope="panchayat", scope_id=panchayat_id, delay_cause_source="m1_ticket_delays", **k)


@dash_r.get("/districts/{district_id}/summary", response_model=KpiOut)
async def district_summary(district_id: str,
                           _: Principal = Depends(require_roles(Role.DISTRICT_OFFICER, Role.DISPATCHER, Role.AUDITOR)),
                           s: AsyncSession = Depends(get_session)) -> KpiOut:
    k = await kpis(s, "district", district_id)
    if k is None:
        raise HTTPException(404, "unknown district")
    return KpiOut(scope="district", scope_id=district_id, delay_cause_source="m1_ticket_delays", **k)


router.include_router(tickets_r)
router.include_router(dispatch_r)
router.include_router(dash_r)
