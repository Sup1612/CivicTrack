"""OWNER: M3. Connects the decision service with the REACH and FLOW data in the database."""

from collections.abc import Callable

from civictrack_contracts.enums import ProblemKind
from civictrack_contracts.models import DecisionRequest
from ct_flow import optimise as flow
from ct_reach import siting

from app.domains.decisions.service import Prepared, Source
from app.domains.flow import repository as flow_repo
from app.domains.reach import platform
from app.domains.reach import repository as reach_repo


async def _reach_fingerprint(district_id: str) -> str:
    async with platform.transaction() as db:
        return await reach_repo.fingerprint(db, district_id)


async def _load_towers(request: DecisionRequest) -> Callable[[], Prepared]:
    async with platform.transaction() as db:
        world = await reach_repo.load_siting_world(db, request.district_id)
    if not world.candidates:
        raise reach_repo.NoData(f"no candidate sites for district {request.district_id}")
    sampler = platform.belief_sampler() if world.beliefs else None
    return lambda: siting.prepare(request, world, sampler)


async def _flow_fingerprint(district_id: str) -> str:
    async with platform.transaction() as db:
        return await flow_repo.fingerprint(db, district_id)


async def _load_cascade(request: DecisionRequest) -> Callable[[], Prepared]:
    async with platform.transaction() as db:
        world = await flow_repo.load_world(db, request.district_id)
    return lambda: flow.prepare(request, world, platform.belief_sampler())


SOURCES = {
    ProblemKind.TOWER_SITING: Source(_reach_fingerprint, _load_towers),
    ProblemKind.CASCADE_REPAIRS: Source(_flow_fingerprint, _load_cascade),
}
