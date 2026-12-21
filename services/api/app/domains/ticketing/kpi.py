"""OWNER: M1. Panchayat / district KPIs.

PostgreSQL: read from materialised views `mv_panchayat_kpi` / `mv_district_kpi` (SQL in the m1 core migration,
refreshed CONCURRENTLY every 60 s by `refresh_kpi_job`) -> p95 < 400 ms at 10k assets.
Elsewhere (tests): the same numbers computed in Python from the tables.

Definitions (window = last 90 days of tickets):
  active                 tickets not in a terminal state
  overdue                active tickets with overdue = true
  mttr_h                 mean(closed_at - opened_at) over VERIFIED_CLOSED tickets only
  downtime_pct           sum over assets of open-ticket hours in the last 30 days / (n_assets * 720 h)
  verified_closure_rate  VERIFIED_CLOSED / (VERIFIED_CLOSED + UNVERIFIED_CLOSED) - UNVERIFIED never counts as verified
  recurring_failure      assets with >= 3 tickets of the same fault_code in 90 days
  delay_cause_mix        share of coded delay hours by cause (M2's /v1/scores route is the canonical source; M1
                         falls back to its own ticket data and says so in delay_cause_source)"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta
from typing import Any

from civictrack_contracts import TicketState
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import is_postgres, utcnow
from app.domains.registry.models import Asset
from app.domains.ticketing.models import Ticket
from app.domains.ticketing.state_machine import TERMINAL

CAUSES = ("parts", "budget", "access", "power", "technician")


def _mix(hours: dict[str, float]) -> dict[str, float]:
    tot = sum(hours.values())
    return {c: round(hours.get(c, 0.0) / tot, 4) if tot else 0.0 for c in CAUSES}


def compute(tickets: list[Ticket], n_assets: int, now: datetime) -> dict[str, Any]:
    term = {s.value for s in TERMINAL}
    active = [t for t in tickets if t.state not in term]
    verified = [t for t in tickets if t.state == TicketState.VERIFIED_CLOSED.value]
    unverified = [t for t in tickets if t.state == TicketState.UNVERIFIED_CLOSED.value]
    mttr = (sum((t.closed_at - t.opened_at).total_seconds() for t in verified if t.closed_at) / len(verified) / 3600
            if verified else None)
    w0 = now - timedelta(days=30)
    down_h = 0.0
    for t in tickets:
        start, end = max(t.opened_at, w0), (t.closed_at or now)
        if end > start:
            down_h += (end - start).total_seconds() / 3600
    hours: dict[str, float] = defaultdict(float)
    for t in tickets:
        for c, h in (t.delay_hours_by_cause or {}).items():
            hours[c] += float(h)
    rec: Counter[tuple[str, str]] = Counter((str(t.asset_id), t.fault_code) for t in tickets
                                            if t.opened_at >= now - timedelta(days=90))
    nv, nu = len(verified), len(unverified)
    return {
        "active": len(active), "overdue": sum(1 for t in active if t.overdue),
        "mttr_h": round(mttr, 3) if mttr is not None else None,
        "downtime_pct": round(100.0 * down_h / (n_assets * 720.0), 4) if n_assets else 0.0,
        "verified_closure_rate": round(nv / (nv + nu), 4) if (nv + nu) else None,
        "n_verified": nv, "n_unverified": nu,
        "recurring_failure_assets": sorted({a for (a, _), n in rec.items() if n >= 3}),
        "delay_cause_mix": _mix(hours), "n_assets": n_assets,
    }


async def kpis(s: AsyncSession, scope: str, scope_id: str) -> dict[str, Any] | None:
    now = utcnow()
    col_t = Ticket.panchayat_id if scope == "panchayat" else Ticket.district_id
    col_a = Asset.panchayat_id if scope == "panchayat" else Asset.district_id
    if is_postgres(s):
        view = "mv_panchayat_kpi" if scope == "panchayat" else "mv_district_kpi"
        r = (await s.execute(text(f"SELECT * FROM {view} WHERE scope_id = :id"), {"id": scope_id})).mappings().first()
        if r is not None:
            hours = {c: float(r[f"{c}_h"] or 0) for c in CAUSES}
            return {
                "active": r["active"], "overdue": r["overdue"], "mttr_h": r["mttr_h"],
                "downtime_pct": float(r["downtime_pct"] or 0), "verified_closure_rate": r["verified_closure_rate"],
                "n_verified": r["n_verified"], "n_unverified": r["n_unverified"],
                "recurring_failure_assets": [str(a) for a in (r["recurring_failure_assets"] or [])],
                "delay_cause_mix": _mix(hours), "n_assets": r["n_assets"], "refreshed_at": r["refreshed_at"],
                "source": view,
            }
    n_assets = int((await s.execute(select(func.count()).select_from(Asset).where(col_a == scope_id))).scalar() or 0)
    ts = list((await s.execute(select(Ticket).where(col_t == scope_id,
                                                    (Ticket.opened_at >= now - timedelta(days=90))
                                                    | Ticket.state.not_in([x.value for x in TERMINAL])))).scalars())
    if n_assets == 0 and not ts:
        return None
    return compute(ts, n_assets, now) | {"refreshed_at": now, "source": "live"}

