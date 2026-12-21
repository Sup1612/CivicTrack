"""OWNER: M1. Platform routes: /v1/ledger/*, /v1/evidence-packs/*, /v1/stream (SSE), /v1/data-versions."""
from __future__ import annotations

import base64
from typing import Any

from civictrack_contracts import LedgerEntry, Role
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import sse
from app.core.db import get_session
from app.core.evidence_pack import PackNotFound, build_pack
from app.core.ledger_repo import DbLedger, register_data_version, to_contract
from app.core.models import DataVersion, EvidencePack, LedgerEntryRow
from app.core.security import STAFF_ROLES, Principal, current_principal, require_roles

router = APIRouter()
ledger_r = APIRouter(prefix="/ledger", tags=["ledger"])
packs_r = APIRouter(prefix="/evidence-packs", tags=["ledger"])


class LedgerEntryFull(BaseModel):
    model_config = ConfigDict(extra="forbid")
    entry: LedgerEntry
    payload_b64: str


class VerifyOut(BaseModel):
    model_config = ConfigDict(extra="forbid")
    valid: bool
    first_bad_seq: int | None
    start_seq: int
    end_seq: int | None
    head_seq: int | None


class DataVersionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset: str = Field(min_length=1, max_length=120)
    version: str = Field(min_length=1, max_length=80)
    sha256: str = Field(pattern="^[0-9a-f]{64}$")
    licence: str | None = None
    source_url: str | None = None


@ledger_r.get("/entries", response_model=list[LedgerEntry])
async def entries(from_seq: int = Query(0, ge=0), to_seq: int | None = Query(None, ge=0),
                  kind: str | None = None, ref_id: str | None = None, limit: int = Query(200, ge=1, le=5000),
                  _: Principal = Depends(require_roles(*STAFF_ROLES)),
                  s: AsyncSession = Depends(get_session)) -> list[LedgerEntry]:
    q = select(LedgerEntryRow).where(LedgerEntryRow.seq >= from_seq)
    if to_seq is not None:
        q = q.where(LedgerEntryRow.seq <= to_seq)
    if kind:
        q = q.where(LedgerEntryRow.kind == kind)
    if ref_id:
        q = q.where(LedgerEntryRow.ref_id == ref_id)
    return [to_contract(r) for r in (await s.execute(q.order_by(LedgerEntryRow.seq).limit(limit))).scalars()]


@ledger_r.get("/entries/{seq}", response_model=LedgerEntryFull)
async def entry(seq: int, _: Principal = Depends(require_roles(*STAFF_ROLES)),
                s: AsyncSession = Depends(get_session)) -> LedgerEntryFull:
    r = await s.get(LedgerEntryRow, seq)
    if r is None:
        raise HTTPException(404, "no such entry")
    return LedgerEntryFull(entry=to_contract(r), payload_b64=base64.b64encode(bytes(r.payload_bytes)).decode())


@ledger_r.get("/verify", response_model=VerifyOut)
async def verify(start_seq: int = Query(0, ge=0), end_seq: int | None = Query(None, ge=0),
                 _: Principal = Depends(require_roles(*STAFF_ROLES)),
                 s: AsyncSession = Depends(get_session)) -> VerifyOut:
    led = DbLedger(s)
    bad = await led.first_bad_seq(start_seq, end_seq)
    return VerifyOut(valid=bad is None, first_bad_seq=bad, start_seq=start_seq, end_seq=end_seq, head_seq=await led.head())


@router.get("/data-versions", tags=["ledger"])
async def data_versions(_: Principal = Depends(current_principal),
                        s: AsyncSession = Depends(get_session)) -> list[dict[str, Any]]:
    return [{"dataset": d.dataset, "version": d.version, "licence": d.licence, "source_url": d.source_url,
             "sha256": d.sha256, "fetched_at": d.fetched_at.isoformat(), "ledger_seq": d.ledger_seq}
            for d in (await s.execute(select(DataVersion).order_by(DataVersion.fetched_at.desc()))).scalars()]


@router.post("/data-versions", status_code=201, tags=["ledger"])
async def add_data_version(body: DataVersionIn, _: Principal = Depends(require_roles(Role.DISTRICT_OFFICER)),
                           s: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    dv = await register_data_version(s, body.dataset, body.version, body.sha256, licence=body.licence,
                                     source_url=body.source_url)
    await s.commit()
    return {"dataset": dv.dataset, "version": dv.version, "ledger_seq": dv.ledger_seq}


@packs_r.get("", summary="Evidence Packs exported so far")
async def list_packs(_: Principal = Depends(require_roles(*STAFF_ROLES)),
                     s: AsyncSession = Depends(get_session)) -> list[dict[str, Any]]:
    rows = (await s.execute(select(EvidencePack).order_by(EvidencePack.created_at.desc()).limit(200))).scalars()
    return [{"id": str(p.id), "ref_id": p.ref_id, "ledger_to_seq": p.ledger_to_seq, "sha256": p.sha256,
             "created_at": p.created_at.isoformat(), "created_by": p.created_by} for p in rows]


@packs_r.get("/{ref_id}.zip", summary="Export the Evidence Pack for a decision_id (or any ledger ref_id, e.g. ticket)")
async def export_pack(ref_id: str, p: Principal = Depends(require_roles(*STAFF_ROLES)),
                      s: AsyncSession = Depends(get_session)) -> Response:
    try:
        data, row = await build_pack(s, ref_id, created_by=p.actor)
    except PackNotFound as e:
        raise HTTPException(404, f"nothing in the ledger for {e}") from e
    await s.commit()
    return Response(data, media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="evidence-pack-{ref_id}.zip"',
                             "X-CT-Pack-Sha256": row.sha256})


@router.get("/stream", tags=["stream"], summary="SSE: ticket.state_changed, certificate.published, decision.created, "
                                               "reachability.updated (role-filtered; Last-Event-ID resumes)")
async def stream(p: Principal = Depends(current_principal),
                 last_event_id: str | None = Header(None, alias="Last-Event-ID")) -> StreamingResponse:
    return StreamingResponse(sse.stream(p, last_event_id), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


router.include_router(ledger_r)
router.include_router(packs_r)
