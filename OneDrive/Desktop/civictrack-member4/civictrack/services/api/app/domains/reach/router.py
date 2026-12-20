"""OWNER: M3. Domain: reach. Replace stubs with real implementations; keep paths and shapes per docs/02_CONTRACTS.md."""
from fastapi import APIRouter

from app.core.stubs import stub_fixture

router = APIRouter(prefix="/reach", tags=["reach"])

@router.get("/reachability")
async def reachability(district_id: str):  # TODO(M3): returns list[ReachabilityItem]
    return stub_fixture("reachability_list.json")

# TODO(M3): POST /signal-samples, GET /gap-map, GET /towers, GET /candidates

