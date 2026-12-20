"""OWNER: M1. Domain: registry. Replace stubs with real implementations; keep paths and shapes per docs/02_CONTRACTS.md."""
from fastapi import APIRouter

from app.core.stubs import stub_fixture

router = APIRouter(prefix="/assets", tags=["registry"])

@router.get("")
async def list_assets():  # TODO(M1)
    return []

