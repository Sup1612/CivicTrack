"""OWNER: M2. Domain: scoring. Replace stubs with real implementations; keep paths and shapes per docs/02_CONTRACTS.md."""
from fastapi import APIRouter

from app.core.stubs import stub_fixture

router = APIRouter(prefix="/scores", tags=["scoring"])

# TODO(M2): GET /technicians/{id}, GET /panchayats/{id}/delay-cause-mix

