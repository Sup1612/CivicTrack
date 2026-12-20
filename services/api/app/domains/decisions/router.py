"""OWNER: M3. Domain: decisions. Paths and shapes per docs/02_CONTRACTS.md."""

from functools import cache
from typing import Annotated
from uuid import UUID

from civictrack_contracts.models import DecisionCard, DecisionRequest, VerificationTask
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from fastapi.responses import JSONResponse

from app.core.stubs import stub_fixture
from app.domains.decisions.repository import PostgresStore
from app.domains.decisions.schemas import RunAccepted
from app.domains.decisions.service import DecisionService
from app.domains.decisions.sources import SOURCES
from app.domains.reach import platform

router = APIRouter(prefix="/decisions", tags=["decisions"])


@cache
def get_service() -> DecisionService:
    return DecisionService(PostgresStore(), platform.get_ledger, platform.publisher(), SOURCES)


Service = Annotated[DecisionService, Depends(get_service)]


@router.post("", status_code=202, dependencies=[Depends(platform.officer)])
async def run_decision(request: DecisionRequest, background: BackgroundTasks, service: Service) -> RunAccepted:
    decision_id = await service.start(request)
    background.add_task(service.run, decision_id, request)
    return RunAccepted(decision_id=decision_id)


@router.get("/voi/tasks", dependencies=[Depends(platform.staff)])
async def voi_tasks(
    district_id: str, service: Service, limit: Annotated[int, Query(ge=1, le=100)] = 20
) -> list[VerificationTask]:
    """What volunteers should measure next, most useful per rupee first."""
    return await service.store.open_tasks(district_id, limit)


@router.post("/{decision_id}/rerun", status_code=202, dependencies=[Depends(platform.officer)])
async def rerun(
    decision_id: UUID,
    background: BackgroundTasks,
    budget_inr: Annotated[int, Query(ge=0)],
    service: Service,
) -> RunAccepted:
    """Same question with another budget. Makes a new card; the old one stays in the ledger."""
    old = await service.store.get(decision_id)
    if old is None:
        raise HTTPException(404, "unknown decision")
    return await run_decision(old.request.model_copy(update={"budget_inr": budget_inr}), background, service)


@router.get(
    "/{decision_id}",
    response_model=DecisionCard,
    responses={202: {"model": RunAccepted}},
    dependencies=[Depends(platform.staff_or_stub)],
)
async def get_decision(decision_id: str, service: Service):
    """202 while the run is going on, 200 with the card, 422 with the reason if no card could be made."""
    if not platform.m3_settings.live:
        return stub_fixture("decision_card.towers.json")
    try:
        run = await service.store.get(UUID(decision_id))
    except ValueError:
        run = None
    if run is None:
        raise HTTPException(404, "unknown decision")
    if run.status == "failed":
        raise HTTPException(422, run.error)
    if run.card is None:
        return JSONResponse(RunAccepted(decision_id=UUID(decision_id)).model_dump(mode="json"), 202)
    return run.card
