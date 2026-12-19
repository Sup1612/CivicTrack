"""OWNER: M2. Domain: audit. Replace stubs with real implementations; keep paths and shapes per docs/02_CONTRACTS.md."""
from fastapi import APIRouter

from app.core.stubs import stub_fixture

router = APIRouter(prefix="/audits", tags=["audit"])

@router.get("/certificate")
async def get_certificate(scope: str):  # TODO(M2): returns AuditCertificate
    return stub_fixture("audit_certificate.block.json")

