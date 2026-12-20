"""OWNER: M1. Domain: channels. Replace stubs with real implementations; keep paths and shapes per docs/02_CONTRACTS.md."""
from fastapi import APIRouter

from app.core.stubs import stub_fixture

router = APIRouter(prefix="/channels", tags=["channels"])

# TODO(M1): POST /sms/webhook, POST /ivr/webhook, POST /ingest/report, POST /ingest/confirmation

