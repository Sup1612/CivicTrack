"""OWNER: M1. Solicitation delivery (§5.8) and volunteer-task creation/assignment (§5.11).

On `solicitation.ranked` each target becomes a channel action:
    original_reporter -> IVR callback (phone known) else SMS
    nearby_verifier   -> SMS to that rater; with no rater_id -> PWA push broadcast for the asset's panchayat
    water_mitra       -> volunteer_tasks(kind=asset_recheck) assigned to the nearest water_mitra
Throttle: at most 3 requests per rater per ticket. Quiet hours 21:00-07:00 local: messages are scheduled for 07:00."""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from civictrack_contracts import Role, TaskKind
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import utcnow
from app.domains.channels.models import VolunteerTask
from app.domains.channels.service import (
    in_quiet_hours,
    log_message,
    next_allowed,
    send_sms,
    solicitations_sent,
)
from app.domains.channels.sms import prompt
from app.domains.registry.models import Asset, Rater, Technician, User
from app.domains.ticketing.models import Ticket
from app.domains.ticketing.priority import haversine_m

MAX_PER_RATER_PER_TICKET = 3


async def nearest_user(s: AsyncSession, role: Role, lon: float | None, lat: float | None,
                       exclude: set[uuid.UUID] | None = None, exclude_panchayat: str | None = None) -> User | None:
    users = (await s.execute(select(User).where(User.role == role.value, User.is_active.is_(True)))).scalars().all()
    best: tuple[float, User] | None = None
    for u in users:
        if exclude and u.id in exclude:
            continue
        if exclude_panchayat and u.panchayat_id == exclude_panchayat:
            continue
        if lon is None or lat is None or u.home_lon is None or u.home_lat is None:
            d = 1e12
        else:
            d = haversine_m(lon, lat, u.home_lon, u.home_lat)
        if best is None or d < best[0]:
            best = (d, u)
    return best[1] if best else None


async def deliver(s: AsyncSession, ticket_id: uuid.UUID, targets: list[dict[str, Any]],
                  now: datetime | None = None, source_event_id: str | None = None) -> list[dict[str, Any]]:
    from app.domains.channels.flows import ivr_callback_for_ticket

    now = now or utcnow()
    t = await s.get(Ticket, ticket_id)
    if t is None:
        return [{"status": "skipped", "reason": "unknown ticket"}]
    asset = await s.get(Asset, t.asset_id)
    assert asset is not None
    actions: list[dict[str, Any]] = []
    for tg in targets:
        kind = tg.get("kind")
        rid = uuid.UUID(str(tg["rater_id"])) if tg.get("rater_id") else None
        rater = await s.get(Rater, rid) if rid else None
        if rater is not None and await solicitations_sent(s, rater.id, t.id) >= MAX_PER_RATER_PER_TICKET:
            actions.append({"kind": kind, "rater_id": str(rid), "status": "throttled"})
            continue
        quiet = in_quiet_hours(now)
        if kind == "water_mitra":
            task = await create_task(s, kind=TaskKind.ASSET_RECHECK, target_kind="asset", target_id=str(asset.id),
                                     lon=asset.lon, lat=asset.lat, value_score=float(tg.get("priority", 1.0)),
                                     ticket_id=t.id, source_event_id=source_event_id)
            actions.append({"kind": kind, "status": "task", "task_id": str(task.id)})
            continue
        if rater is None:  # broadcast to the PWA users of this panchayat
            body = prompt("kn", "sms.solicit", code=asset.short_code)
            log_message(s, channel="push", direction="out", body=body, purpose="solicitation", ticket_id=t.id,
                        status="scheduled" if quiet else "queued", send_after=next_allowed(now) if quiet else None)
            actions.append({"kind": kind, "status": "push_scheduled" if quiet else "push_queued"})
            continue
        if kind == "original_reporter" and rater.phone_enc is not None:
            if quiet:
                log_message(s, channel="ivr", direction="out", body=f"callback ticket {t.id}", purpose="solicitation",
                            rater_id=rater.id, ticket_id=t.id, status="scheduled", send_after=next_allowed(now))
                actions.append({"kind": kind, "rater_id": str(rid), "status": "ivr_scheduled"})
            else:
                sess = await ivr_callback_for_ticket(s, rater, t)
                log_message(s, channel="ivr", direction="out", body=f"callback {sess.sid}", purpose="solicitation",
                            rater_id=rater.id, ticket_id=t.id, status="sent")
                actions.append({"kind": kind, "rater_id": str(rid), "status": "ivr_callback", "session": sess.sid})
            continue
        m = await send_sms(s, rater, prompt(rater.preferred_lang or "kn", "sms.solicit", code=asset.short_code),
                           purpose="solicitation", ticket_id=t.id, now=now, respect_quiet_hours=True)
        actions.append({"kind": kind, "rater_id": str(rid), "status": f"sms_{m.status}"})
    return actions


async def create_task(s: AsyncSession, *, kind: TaskKind, target_kind: str, target_id: str, lon: float | None,
                      lat: float | None, value_score: float = 0.0, cost_est_inr: int = 0,
                      decision_id: uuid.UUID | None = None, audit_id: uuid.UUID | None = None,
                      ticket_id: uuid.UUID | None = None, due_at: datetime | None = None,
                      source_event_id: str | None = None, task_id: uuid.UUID | None = None) -> VolunteerTask:
    """Insert + assign. water_mitra for checks; auditor for closure audits with the conflict-of-interest guard
    (never the ticket's technician, never someone from the ticket's panchayat)."""
    if task_id is not None:
        existing = await s.get(VolunteerTask, task_id)
        if existing is not None:
            return existing
    if audit_id is not None:
        existing = (await s.execute(select(VolunteerTask).where(VolunteerTask.audit_id == audit_id))).scalar_one_or_none()
        if existing is not None:
            return existing
    task = VolunteerTask(id=task_id or uuid.uuid4(), kind=kind.value, target_kind=target_kind, target_id=target_id,
                         lon=lon, lat=lat, value_score=value_score, cost_est_inr=cost_est_inr,
                         created_by_decision_id=decision_id, audit_id=audit_id, ticket_id=ticket_id, due_at=due_at,
                         source_event_id=source_event_id, status="open", result={})
    if kind == TaskKind.CLOSURE_AUDIT:
        exclude: set[uuid.UUID] = set()
        pan = None
        if ticket_id:
            t = await s.get(Ticket, ticket_id)
            if t is not None:
                pan = t.panchayat_id
                for tech_id in {t.claimed_by_technician_id, t.assigned_technician_id} - {None}:
                    tech = await s.get(Technician, tech_id)
                    if tech is not None and tech.user_id:
                        exclude.add(tech.user_id)
        u = await nearest_user(s, Role.AUDITOR, lon, lat, exclude=exclude, exclude_panchayat=pan)
    else:
        u = await nearest_user(s, Role.WATER_MITRA, lon, lat)
    if u is not None:
        task.assigned_to, task.status = u.id, "assigned"
    s.add(task)
    await s.flush()
    return task
