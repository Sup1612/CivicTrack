"""OWNER: M2. Routes: GET /v1/audits/certificate, GET /v1/audits, POST /v1/audits/{audit_id}/result."""
from __future__ import annotations

from civictrack_contracts.enums import AuditPopulation, Role
from civictrack_contracts.interfaces import Ledger
from civictrack_contracts.models import AuditCertificate
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session
from app.domains.verification.deps import (
    Principal,
    Publisher,
    get_ledger,
    get_principal,
    get_publisher,
    now_utc,
    require,
)
from app.domains.verification.service import Ctx

from . import service
from .models import AuditRow
from .schemas import AuditOut, AuditResultIn

router = APIRouter(prefix="/audits", tags=["audit"])
OVERSIGHT = (Role.AUDITOR, Role.PANCHAYAT_OFFICER, Role.DISTRICT_OFFICER, Role.ADMIN)


@router.get("/certificate", response_model=AuditCertificate)
async def certificate(scope: str = Query(pattern=r"^(panchayat|block|district):[\w\-.]+$"),
                      population: AuditPopulation = AuditPopulation.ALL_CLOSURES, s: AsyncSession = Depends(get_session),
                      _p: Principal = Depends(get_principal)) -> AuditCertificate:
    """Anytime-valid 95% upper bound on the false-closure rate. Only audit_kind='random' audits count."""
    return await service.latest_certificate(s, scope, population)


@router.get("", response_model=list[AuditOut])
async def list_audits(stratum: str | None = None, pending_only: bool = False, limit: int = Query(100, le=500),
                      s: AsyncSession = Depends(get_session), _p: Principal = Depends(require(*OVERSIGHT))) -> list[AuditOut]:
    q = select(AuditRow).order_by(AuditRow.sampled_at.desc(), AuditRow.audit_id).limit(limit)
    if stratum:
        q = q.where(AuditRow.stratum == stratum)
    if pending_only:
        q = q.where(AuditRow.still_broken.is_(None))
    return [AuditOut(audit_id=r.audit_id, ticket_id=r.ticket_id, stratum=r.stratum, audit_kind=r.audit_kind, population=r.population,
                     sampled_at=r.sampled_at, audited_at=r.audited_at, still_broken=r.still_broken) for r in (await s.execute(q)).scalars()]


@router.post("/{audit_id}/result", response_model=AuditOut)
async def post_result(audit_id: str, body: AuditResultIn, s: AsyncSession = Depends(get_session), p: Principal = Depends(require(Role.AUDITOR, Role.ADMIN)),
                      ledger: Ledger = Depends(get_ledger), publish: Publisher = Depends(get_publisher)) -> AuditOut:
    ctx = Ctx(s, publish, now_utc())
    try:
        r = await service.record_result(ctx, ledger, audit_id, body.still_broken, auditor_id=p.subject, audited_at=body.audited_at)
    except LookupError:
        raise HTTPException(404, "unknown audit") from None
    await s.commit()
    return AuditOut(audit_id=r.audit_id, ticket_id=r.ticket_id, stratum=r.stratum, audit_kind=r.audit_kind, population=r.population,
                    sampled_at=r.sampled_at, audited_at=r.audited_at, still_broken=r.still_broken)
