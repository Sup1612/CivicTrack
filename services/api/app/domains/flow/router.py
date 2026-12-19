"""OWNER: M3. Domain: flow. Replace stubs with real implementations; keep paths and shapes per docs/02_CONTRACTS.md."""
from fastapi import APIRouter

from app.core.stubs import stub_fixture

router = APIRouter(prefix="/flow", tags=["flow"])

# TODO(M3): GET /graph, POST /simulate, GET /edges/{id}

