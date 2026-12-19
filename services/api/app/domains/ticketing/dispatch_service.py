"""OWNER: M1. DB wrapper around the dispatch solver: load TRIAGED tickets + technicians, solve, assign, record."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from civictrack_contracts import TicketState
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import utcnow
from app.domains.registry.models import Asset, Technician
from app.domains.ticketing import service
from app.domains.ticketing.dispatch import SOLVER_VERSION, Tech, TicketJob, greedy_nearest
from app.domains.ticketing.models import Assignment, Ticket
from app.domains.ticketing.policies import POLICIES


async def load_problem(s: AsyncSession, now: datetime) -> tuple[list[TicketJob], list[Tech], dict[Any, Ticket]]:
    rows = (await s.execute(select(Ticket, Asset).join(Asset, Asset.id == Ticket.asset_id)
                            .where(Ticket.state == TicketState.TRIAGED.value))).all()
    tickets: dict[Any, Ticket] = {}
    jobs: list[TicketJob] = []
    for t, a in rows:
        await service.refresh_priority(s, t, a, now)
        tickets[t.id] = t
        jobs.append(TicketJob(id=t.id, lon=a.lon, lat=a.lat, fault_code=t.fault_code, asset_class=a.asset_class,
                              priority=t.priority, opened_at=t.opened_at, severity=t.severity))
    techs = [Tech(id=k.id, lon=k.home_lon, lat=k.home_lat, skills=list(k.skills or []), capacity=k.capacity,
                  open_jobs=await service.open_jobs(s, k.id), spare_part_wait_h=k.spare_part_wait_h)
             for k in (await s.execute(select(Technician).where(Technician.active.is_(True)))).scalars()]
    return jobs, techs, tickets


async def run_dispatch(s: AsyncSession, *, policy: str = "min_cost", actor: str = "system:dispatch_job",
                       now: datetime | None = None) -> dict[str, Any]:
    now = now or utcnow()
    jobs, techs, tickets = await load_problem(s, now)
    res = POLICIES[policy](jobs, techs)
    baseline = greedy_nearest(jobs, techs) if policy == "min_cost" else None
    assigned = []
    for m in res.matches:
        t = tickets[m.ticket_id]
        await service.assign(s, t, m.technician_id, actor=actor, now=now, reason=f"dispatch {policy} cost={m.cost}")
        s.add(Assignment(ticket_id=t.id, technician_id=m.technician_id, cost=m.cost, solved_at=now,
                         solver_version=SOLVER_VERSION, policy=policy))
        assigned.append({"ticket_id": str(t.id), "technician_id": str(m.technician_id), "cost": m.cost})
    unassigned = [{"ticket_id": str(k), "reason": v} for k, v in res.unassigned.items()]
    await s.flush()
    return {"solved_at": now, "solver_version": SOLVER_VERSION, "policy": policy, "assigned": assigned,
            "unassigned": unassigned, "total_cost": res.total_cost,
            "baseline_greedy_cost": baseline.total_cost if baseline else None}
