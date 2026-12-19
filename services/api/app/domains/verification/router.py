"""OWNER: M2. Domain: verification. Replace stubs with real implementations; keep paths and shapes per docs/02_CONTRACTS.md."""
from fastapi import APIRouter

from app.core.stubs import stub_fixture

router = APIRouter(prefix="/belief", tags=["verification"])

@router.get("/{object_kind}/{object_id}")
async def get_belief(object_kind: str, object_id: str):  # TODO(M2): returns BeliefState
    return stub_fixture("belief_state.asset.json")

