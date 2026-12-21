"""OWNER: M2. Technician scores (verified outcomes only), delay-cause mix, block aggregates and preventive-visit candidates."""
from __future__ import annotations

import json
from typing import Any

import pandas as pd
from civictrack_contracts.enums import CandidateKind
from civictrack_contracts.models import Candidate
from ct_belief.scoring import delay_cause_mix, technician_scores
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.verification import reader
from app.domains.verification.models import AssetHazardRow
from app.domains.verification.service import Ctx

from .models import TechnicianScoreRow

PREVENTIVE_VISIT_COST_INR = 1500   # [VERIFY] placeholder until the Panchayat/operator gives a real figure


async def refit_scores(ctx: Ctx) -> dict[str, Any]:
    rows = await reader.technician_ticket_rows(ctx.session)
    if not rows:
        return dict(skipped=True, n_rows=0)
    df = pd.DataFrame(rows)
    df["closed_at"] = pd.to_datetime(df["closed_at"], utc=True); df["sla_deadline"] = pd.to_datetime(df["sla_deadline"], utc=True)
    df["first_time_fix"] = (df["escalation_level"] == 0).astype(int)
    df["reopened"] = (df["escalation_level"] > 0).astype(int)
    eff = df["sla_deadline"] + pd.to_timedelta(df["paused_h"].astype(float), unit="h")        # coded external delays never count against the technician
    df["sla_met"] = (df["closed_at"] <= eff).astype(int)
    sc = technician_scores(df)
    for r in sc.itertuples(index=False):
        row = await ctx.session.get(TechnicianScoreRow, r.technician_id)
        vals = dict(block_id=r.block_id, n=int(r.n), observed_rate=float(r.observed_rate), expected_rate=float(r.expected_rate), score=float(r.score), updated_at=ctx.now)
        if row is None:
            ctx.session.add(TechnicianScoreRow(technician_id=r.technician_id, consent_publish=False, **vals))
        else:
            for k, v in vals.items():
                setattr(row, k, v)
    await ctx.session.flush()
    return dict(skipped=False, n_technicians=len(sc), n_rows=len(df))


async def delay_mix(s: AsyncSession, panchayat_id: str) -> dict[str, float]:
    tot: dict[str, float] = {}
    for r in await reader.delay_hours_by_cause(s, panchayat_id):
        d = r["delay_hours"]; d = json.loads(d) if isinstance(d, str) else d
        for k, v in (d or {}).items():
            tot[k] = tot.get(k, 0.0) + float(v)
    return delay_cause_mix(tot)


async def block_aggregate(s: AsyncSession, block_id: str) -> dict[str, Any]:
    rows = (await s.execute(select(TechnicianScoreRow).where(TechnicianScoreRow.block_id == block_id))).scalars().all()
    n = sum(r.n for r in rows)
    return dict(block_id=block_id, n_technicians=len(rows), n_tickets=n, mean_score=(sum(r.score * r.n for r in rows) / n if n else None))


async def preventive_candidates(s: AsyncSession, district_id: str, limit: int = 50, visit_cost_inr: int = PREVENTIVE_VISIT_COST_INR) -> list[Candidate]:
    assets = await reader.district_assets(s, district_id)
    pops = await reader.asset_pop(s)
    hz = {h.asset_id: h for h in (await s.execute(select(AssetHazardRow))).scalars()}
    out: list[Candidate] = []
    for a in assets:
        h = hz.get(a["asset_id"])
        if h is None:
            continue
        out.append(Candidate(candidate_id=f"visit-{a['asset_id']}", kind=CandidateKind.PREVENTIVE_VISIT, cost_inr=visit_cost_inr, group_id=a["block_id"], harm=0.0,
                             label=f"Preventive visit: {a['name']}",
                             payload=dict(asset_id=a["asset_id"], risk_30d=h.risk_30d, expected_downtime_days_if_fail=h.expected_downtime_days_if_fail,
                                          pop_served=pops.get(a["asset_id"], 0.0), model=h.model)))
    out.sort(key=lambda c: -(c.payload["risk_30d"] * c.payload["expected_downtime_days_if_fail"] * max(c.payload["pop_served"], 1.0)))
    return out[:limit]
