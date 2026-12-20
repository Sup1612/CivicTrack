"""OWNER: M2. Routes: /v1/scores/*, /v1/risk/*. Privacy: no per-person league tables without consent_publish."""
from __future__ import annotations

from civictrack_contracts.enums import Role
from civictrack_contracts.models import Candidate
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.domains.verification.deps import Principal, get_principal, require
from app.domains.verification.models import AssetHazardRow

from . import service
from .models import TechnicianScoreRow
from .schemas import BlockScoreOut, DelayMixOut, RiskAssetOut, TechnicianScoreOut

router = APIRouter(tags=["scoring"])
scores = APIRouter(prefix="/scores")
risk = APIRouter(prefix="/risk")
OFFICERS = (Role.PANCHAYAT_OFFICER, Role.DISTRICT_OFFICER, Role.ADMIN, Role.DISPATCHER)


def _out(r: TechnicianScoreRow) -> TechnicianScoreOut:
    return TechnicianScoreOut(technician_id=r.technician_id, block_id=r.block_id, n=r.n, observed_rate=r.observed_rate, expected_rate=r.expected_rate, score=r.score)


@scores.get("/technicians/ranking", response_model=list[TechnicianScoreOut])
async def ranking(block_id: str | None = None, s: AsyncSession = Depends(get_session), _p: Principal = Depends(require(Role.ADMIN))) -> list[TechnicianScoreOut]:
    """Per-person league table: ADMIN only, and only technicians who consented to publication."""
    q = select(TechnicianScoreRow).where(TechnicianScoreRow.consent_publish.is_(True)).order_by(TechnicianScoreRow.score.desc())
    if block_id:
        q = q.where(TechnicianScoreRow.block_id == block_id)
    return [_out(r) for r in (await s.execute(q)).scalars()]


@scores.get("/technicians/{technician_id}", response_model=TechnicianScoreOut)
async def technician_score(technician_id: str, s: AsyncSession = Depends(get_session), p: Principal = Depends(get_principal)) -> TechnicianScoreOut:
    r = await s.get(TechnicianScoreRow, technician_id)
    if r is None:
        raise HTTPException(404, "no score yet")
    own = p.role == Role.TECHNICIAN and p.subject == technician_id
    if not (own or p.role == Role.ADMIN or (p.role in OFFICERS and r.consent_publish)):
        raise HTTPException(403, "per-person scores are visible to the technician and, with consent, to officers")
    return _out(r)


@scores.get("/blocks/{block_id}", response_model=BlockScoreOut)
async def block_scores(block_id: str, s: AsyncSession = Depends(get_session), _p: Principal = Depends(require(*OFFICERS))) -> BlockScoreOut:
    return BlockScoreOut(**await service.block_aggregate(s, block_id))


@scores.get("/panchayats/{panchayat_id}/delay-cause-mix", response_model=DelayMixOut)
async def delay_cause_mix(panchayat_id: str, s: AsyncSession = Depends(get_session), _p: Principal = Depends(require(*OFFICERS, Role.AUDITOR))) -> DelayMixOut:
    return DelayMixOut(panchayat_id=panchayat_id, mix=await service.delay_mix(s, panchayat_id))


@risk.get("/assets", response_model=list[RiskAssetOut])
async def risk_assets(limit: int = Query(50, le=500), s: AsyncSession = Depends(get_session), _p: Principal = Depends(require(*OFFICERS))) -> list[RiskAssetOut]:
    rows = (await s.execute(select(AssetHazardRow).order_by(AssetHazardRow.risk_30d.desc(), AssetHazardRow.asset_id).limit(limit))).scalars().all()
    return [RiskAssetOut(asset_id=r.asset_id, model=r.model, risk_30d=r.risk_30d, expected_downtime_days_if_fail=r.expected_downtime_days_if_fail) for r in rows]


@risk.get("/preventive-candidates", response_model=list[Candidate])
async def preventive_candidates(district_id: str, limit: int = Query(50, le=500), s: AsyncSession = Depends(get_session),
                                _p: Principal = Depends(require(*OFFICERS))) -> list[Candidate]:
    """Candidate-shaped rows (kind=preventive_visit) that M3's engine optimises. M2 does NOT run the optimiser."""
    return await service.preventive_candidates(s, district_id, limit)


router.include_router(scores)
router.include_router(risk)
