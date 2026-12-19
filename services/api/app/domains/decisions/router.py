"""OWNER: M3. Domain: decisions. Replace stubs with real implementations; keep paths and shapes per docs/02_CONTRACTS.md."""
from fastapi import APIRouter

from app.core.stubs import stub_fixture

router = APIRouter(prefix="/decisions", tags=["decisions"])

@router.get("/{decision_id}")
async def get_decision(decision_id: str):  # TODO(M3): returns DecisionCard
    return stub_fixture("decision_card.towers.json")

# TODO(M3): POST "" (run), POST /{id}/rerun, GET /voi/tasks

