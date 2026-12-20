"""OWNER: M2. Routes: /v1/belief/*, /v1/verification/{ticket_id}."""
from __future__ import annotations

from civictrack_contracts.enums import BeliefObjectKind, Role
from civictrack_contracts.models import BeliefState
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session

from . import service
from .deps import Principal, get_principal, now_utc, require
from .models import SolicitationRow, VerificationDecisionRow
from .schemas import BeliefBatchIn, BeliefBatchOut, PosteriorPoint, SolicitationOut, VerificationStatus

STAFF = (Role.TECHNICIAN, Role.DISPATCHER, Role.PANCHAYAT_OFFICER, Role.DISTRICT_OFFICER, Role.AUDITOR, Role.ADMIN, Role.WATER_MITRA)

router = APIRouter(tags=["verification"])
belief = APIRouter(prefix="/belief")
verification = APIRouter(prefix="/verification")


@belief.post("/batch", response_model=BeliefBatchOut)
async def belief_batch(body: BeliefBatchIn, s: AsyncSession = Depends(get_session), _p: Principal = Depends(get_principal)) -> BeliefBatchOut:
    out = []
    for ref in body.items:
        b = await service.get_belief(s, ref.object_kind, ref.object_id)
        if b is not None:
            out.append(b)
    return BeliefBatchOut(items=out)


@belief.get("/{object_kind}/{object_id}", response_model=BeliefState)
async def get_belief(object_kind: BeliefObjectKind, object_id: str, s: AsyncSession = Depends(get_session), _p: Principal = Depends(get_principal)) -> BeliefState:
    b = await service.get_belief(s, object_kind.value, object_id)
    if b is None:
        raise HTTPException(404, "no belief recorded for this object yet")
    return b


@verification.get("/{ticket_id}", response_model=VerificationStatus)
async def verification_status(ticket_id: str, s: AsyncSession = Depends(get_session), _p: Principal = Depends(require(*STAFF))) -> VerificationStatus:
    dec = await s.get(VerificationDecisionRow, ticket_id)
    hist = await service.posterior_history(s, ticket_id, now_utc())
    sol = (await s.execute(select(SolicitationRow).where(SolicitationRow.ticket_id == ticket_id).order_by(SolicitationRow.priority.desc(), SolicitationRow.id))).scalars().all()
    if dec is None and not hist and not sol:
        raise HTTPException(404, "no verification activity for this ticket")
    return VerificationStatus(ticket_id=ticket_id, latest_action=dec.action if dec else None, latest_p_good=dec.p_good if dec else None,
                              n_effective_votes=dec.n_effective_votes if dec else None, history=[PosteriorPoint(**h) for h in hist],
                              solicitations=[SolicitationOut(rater_id=r.rater_id, kind=r.kind, priority=r.priority, status=r.status) for r in sol])


router.include_router(belief)
router.include_router(verification)
