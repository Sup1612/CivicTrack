"""OWNER: M1. Domain: channels. Routes: /v1/ingest/*, /v1/channels/*, /v1/media/*, /v1/tasks*."""
from __future__ import annotations

import hmac
import uuid
from typing import Any

from civictrack_contracts import EvidenceIn, EvidenceKind, EvidenceOut, Role, TaskKind
from civictrack_contracts.events import EventName
from fastapi import APIRouter, Body, Depends, Header, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.db import get_session, utcnow
from app.core.events import emit, kick_relay
from app.core.security import STAFF_ROLES, Principal, current_principal, require_roles
from app.core.storage import get_storage
from app.domains.channels import flows
from app.domains.channels.ingest import BadMedia, ConsentRequired, IngestResult, TargetNotFound, ingest
from app.domains.channels.models import ChannelMessage, VolunteerTask
from app.domains.channels.service import message_body
from app.domains.channels.sms import GATEWAYS, InboundSms, SandboxGateway, get_gateway
from app.domains.registry.models import MediaObject

router = APIRouter()
ingest_r = APIRouter(prefix="/ingest", tags=["channels"])
channels_r = APIRouter(prefix="/channels", tags=["channels"])
media_r = APIRouter(prefix="/media", tags=["channels"])
tasks_r = APIRouter(prefix="/tasks", tags=["channels"])


# ================================================================================================ ingest
async def _ingest(s: AsyncSession, ev: EvidenceIn, p: Principal, response: Response) -> EvidenceOut:
    try:
        r: IngestResult = await ingest(s, ev, principal=p)
        await s.commit()
    except ConsentRequired as e:
        await s.rollback()
        raise HTTPException(403, str(e)) from e
    except TargetNotFound as e:
        await s.rollback()
        raise HTTPException(404, str(e)) from e
    except BadMedia as e:
        await s.rollback()
        raise HTTPException(422, str(e)) from e
    except IntegrityError:  # concurrent duplicate client_event_id -> replay
        await s.rollback()
        r = await ingest(s, ev, principal=p)
    if r.replay:
        response.status_code = 200
        response.headers["Idempotent-Replay"] = "true"
    else:
        response.status_code = 201
        await kick_relay()
    if r.ticket_id:
        response.headers["X-CT-Ticket-Id"] = str(r.ticket_id)
    return r.evidence


@ingest_r.post("/report", response_model=EvidenceOut, status_code=201,
               responses={200: {"description": "Idempotent replay (header Idempotent-Replay: true)"}})
async def ingest_report(ev: EvidenceIn, response: Response, p: Principal = Depends(current_principal),
                        s: AsyncSession = Depends(get_session)) -> EvidenceOut:
    if ev.kind != EvidenceKind.CITIZEN_REPORT:
        raise HTTPException(422, "kind must be citizen_report")
    return await _ingest(s, ev, p, response)


@ingest_r.post("/confirmation", response_model=EvidenceOut, status_code=201,
               responses={200: {"description": "Idempotent replay (header Idempotent-Replay: true)"}})
async def ingest_confirmation(ev: EvidenceIn, response: Response, p: Principal = Depends(current_principal),
                              s: AsyncSession = Depends(get_session)) -> EvidenceOut:
    if ev.kind != EvidenceKind.CITIZEN_CONFIRMATION:
        raise HTTPException(422, "kind must be citizen_confirmation")
    return await _ingest(s, ev, p, response)


@ingest_r.post("/evidence", response_model=EvidenceOut, status_code=201,
               summary="Other evidence kinds (volunteer_photo, official_record; panchayat-console assisted entry)")
async def ingest_other(ev: EvidenceIn, response: Response,
                       p: Principal = Depends(current_principal),
                       s: AsyncSession = Depends(get_session)) -> EvidenceOut:
    if ev.kind == EvidenceKind.TECHNICIAN_PROOF:
        raise HTTPException(422, "technician proof goes through POST /v1/tickets/{id}/claim-fixed")
    if ev.kind == EvidenceKind.OFFICIAL_RECORD and not p.is_staff:
        raise HTTPException(403, "official records are entered by staff")
    return await _ingest(s, ev, p, response)


# ================================================================================================ channels
def _check_secret(secret: str | None) -> None:
    if not secret or not hmac.compare_digest(secret, settings.webhook_secret):
        raise HTTPException(401, "bad webhook secret")


class IvrWebhookIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event: str = Field(pattern="^(missed_call|answered|dtmf)$")
    from_: str | None = Field(default=None, alias="from")
    session_id: str | None = None
    digits: str | None = Field(default=None, max_length=12, pattern=r"^[0-9#*]*$")


@channels_r.post("/sms/webhook")
async def sms_webhook(payload: dict[str, Any] = Body(...), vendor: str = Query("sandbox"),
                      x_ct_webhook_secret: str | None = Header(None),
                      s: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    _check_secret(x_ct_webhook_secret)
    gw = get_gateway() if vendor == get_gateway().name else GATEWAYS.get(vendor, SandboxGateway)()
    try:
        msg: InboundSms = gw.parse_inbound(payload)
    except (KeyError, TypeError) as e:
        raise HTTPException(422, f"unparseable {vendor} payload") from e
    if len(msg.text) > 480:
        raise HTTPException(413, "SMS too long")
    try:
        out = await flows.handle_sms(s, msg)
        await s.commit()
    except IntegrityError:  # vendor retried the same message concurrently
        await s.rollback()
        return {"action": "duplicate"}
    await kick_relay()
    return out


@channels_r.post("/ivr/webhook")
async def ivr_webhook(body: IvrWebhookIn, x_ct_webhook_secret: str | None = Header(None),
                      s: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    _check_secret(x_ct_webhook_secret)
    if body.event == "missed_call":
        if not body.from_:
            raise HTTPException(422, "from is required")
        reply = await flows.ivr_missed_call(s, body.from_)
    else:
        if not body.session_id:
            raise HTTPException(422, "session_id is required")
        reply = await flows.ivr_input(s, body.session_id, body.digits or "")
    await s.commit()
    await kick_relay()
    return reply.__dict__


@channels_r.get("/sandbox/outbox", summary="Sandbox gateway: SMS that would have been sent (dev only)")
async def sandbox_outbox(limit: int = Query(50, le=500), _: Principal = Depends(require_roles(Role.ADMIN,
                                                                                            Role.DISPATCHER)),
                         s: AsyncSession = Depends(get_session)) -> list[dict[str, Any]]:
    if settings.env == "prod":
        raise HTTPException(404, "not available")
    rows = (await s.execute(select(ChannelMessage).order_by(ChannelMessage.created_at.desc()).limit(limit))).scalars()
    return [{"id": str(m.id), "channel": m.channel, "direction": m.direction, "purpose": m.purpose,
             "status": m.status, "body": message_body(m), "ticket_id": str(m.ticket_id) if m.ticket_id else None,
             "send_after": m.send_after.isoformat() if m.send_after else None,
             "created_at": m.created_at.isoformat()} for m in rows]


# ================================================================================================ media
class UploadIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    content_type: str = Field(pattern="^image/(jpeg|png|webp)$")
    consent_id: uuid.UUID | None = None


@media_r.post("/uploads", status_code=201)
async def create_upload(body: UploadIn, p: Principal = Depends(current_principal),
                        s: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    if p.kind == "citizen" and body.consent_id is None:
        raise HTTPException(403, "citizen photos need a photo consent_id")
    m = MediaObject(id=uuid.uuid4(), status="pending", content_type=body.content_type, consent_id=body.consent_id,
                    uploaded_by=p.actor)
    m.original_key = f"originals/{m.id}"
    s.add(m)
    await s.commit()
    return {"media_id": str(m.id), "upload_url": get_storage().presign_put(m.original_key, body.content_type),
            "method": "PUT", "direct_upload": f"/v1/media/{m.id}/blob"}


@media_r.put("/{media_id}/blob", status_code=204, summary="Direct upload fallback (when presigned PUT is unusable)")
async def put_blob(media_id: uuid.UUID, request: Request, p: Principal = Depends(current_principal),
                   s: AsyncSession = Depends(get_session)) -> Response:
    m = await s.get(MediaObject, media_id)
    if m is None or m.status != "pending" or m.uploaded_by != p.actor or not m.original_key:
        raise HTTPException(404, "no pending upload")
    data = await request.body()
    if len(data) > 15_000_000:
        raise HTTPException(413, "image too large")
    get_storage().put(m.original_key, data, m.content_type or "application/octet-stream")
    return Response(status_code=204)


@media_r.post("/{media_id}/complete")
async def complete_upload(media_id: uuid.UUID, p: Principal = Depends(current_principal),
                          s: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    m = await s.get(MediaObject, media_id)
    if m is None or m.uploaded_by != p.actor:
        raise HTTPException(404, "media not found")
    if m.status != "pending":
        return {"media_id": str(m.id), "status": m.status}
    if not m.original_key or not get_storage().exists(m.original_key):
        raise HTTPException(409, "upload the file first")
    if settings.env == "test":
        from app.domains.channels.media import process_media

        res = await process_media(m.id)
        return {"media_id": str(m.id), **res}
    from app.workers.celery_app import celery

    celery.send_task("channels.process_media_job", args=[str(m.id)])
    return {"media_id": str(m.id), "status": "processing"}


@media_r.get("/{media_id}")
async def get_media(media_id: uuid.UUID, _: Principal = Depends(current_principal),
                    s: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    m = await s.get(MediaObject, media_id)
    if m is None:
        raise HTTPException(404, "media not found")
    st = get_storage()
    return {"media_id": str(m.id), "status": m.status, "sha256": m.sha256, "blurred": m.blurred,
            "exif_stripped": m.exif_stripped, "faces_blurred": m.faces_blurred,
            "url": st.presign_get(m.object_key) if m.object_key else None,
            "thumb_url": st.presign_get(m.thumb_key) if m.thumb_key else None}


@media_r.get("/{media_id}/view", summary="The processed (EXIF-stripped, face-blurred) image, through the API")
async def view_media(media_id: uuid.UUID, thumb: bool = False, _: Principal = Depends(current_principal),
                     s: AsyncSession = Depends(get_session)) -> Response:
    """Browsers cannot reach the object store's internal hostname, so the dashboard reads photos here."""
    m = await s.get(MediaObject, media_id)
    key = (m.thumb_key if thumb else m.object_key) if m else None
    if m is None or m.status != "ready" or not key:
        raise HTTPException(404, "no processed image")
    return Response(get_storage().get(key), media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})


# ================================================================================================ tasks
def _task_dict(t: VolunteerTask) -> dict[str, Any]:
    return {"id": str(t.id), "kind": t.kind, "target_kind": t.target_kind, "target_id": t.target_id,
            "geom": {"lon": t.lon, "lat": t.lat} if t.lon is not None else None, "value_score": t.value_score,
            "cost_est_inr": t.cost_est_inr, "status": t.status, "assigned_to": str(t.assigned_to) if t.assigned_to else None,
            "ticket_id": str(t.ticket_id) if t.ticket_id else None, "audit_id": str(t.audit_id) if t.audit_id else None,
            "created_by_decision_id": str(t.created_by_decision_id) if t.created_by_decision_id else None,
            "due_at": t.due_at.isoformat() if t.due_at else None,
            "completed_at": t.completed_at.isoformat() if t.completed_at else None}


@tasks_r.get("")
async def list_tasks(status: str | None = None, kind: TaskKind | None = None, mine: bool = True,
                     p: Principal = Depends(require_roles(*STAFF_ROLES)),
                     s: AsyncSession = Depends(get_session)) -> list[dict[str, Any]]:
    q = select(VolunteerTask)
    if mine and p.role in (Role.WATER_MITRA, Role.AUDITOR):
        q = q.where(VolunteerTask.assigned_to == p.id)
    if status:
        q = q.where(VolunteerTask.status == status)
    if kind:
        q = q.where(VolunteerTask.kind == kind.value)
    return [_task_dict(t) for t in (await s.execute(q.order_by(VolunteerTask.created_at.desc()).limit(500))).scalars()]


class TaskCompleteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    evidence: EvidenceIn | None = None
    still_broken: bool | None = None  # closure_audit only
    note: str | None = Field(default=None, max_length=1000)


@tasks_r.post("/{task_id}/complete")
async def complete_task(task_id: uuid.UUID, body: TaskCompleteIn,
                        p: Principal = Depends(require_roles(Role.WATER_MITRA, Role.AUDITOR)),
                        s: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    t = await s.get(VolunteerTask, task_id)
    if t is None:
        raise HTTPException(404, "task not found")
    if t.assigned_to not in (None, p.id) and p.role != Role.ADMIN:
        raise HTTPException(403, "task assigned to someone else")
    if t.status == "completed":
        return _task_dict(t)
    evidence_id = None
    if t.kind == TaskKind.CLOSURE_AUDIT.value:
        if p.role not in (Role.AUDITOR, Role.ADMIN):
            raise HTTPException(403, "closure audits are done by auditors")
        if body.still_broken is None:
            raise HTTPException(422, "still_broken is required for closure_audit")
        t.result = {"still_broken": body.still_broken, "note": body.note, "auditor_id": str(p.id)}
        # M2 persists the audit result (audits table is M2's): event + M2 route POST /v1/audits/{id}/result
        await emit(s, EventName.AUDIT_RECORDED, {"audit_id": str(t.audit_id), "ticket_id": str(t.ticket_id),
                                                 "still_broken": body.still_broken, "auditor_id": str(p.id),
                                                 "audited_at": utcnow().isoformat()},
                   aggregate_id=str(t.ticket_id))
    else:
        if body.evidence is None:
            raise HTTPException(422, "evidence is required")
        try:
            r = await ingest(s, body.evidence, principal=p)
        except ConsentRequired as e:
            raise HTTPException(403, str(e)) from e
        except (TargetNotFound, BadMedia) as e:
            raise HTTPException(422, str(e)) from e
        evidence_id = str(r.evidence.id)
        t.result = {"evidence_id": evidence_id, "note": body.note}
    t.status, t.completed_at, t.assigned_to = "completed", utcnow(), t.assigned_to or p.id
    await emit(s, EventName.VOLUNTEER_TASK_COMPLETED, {"task_id": str(t.id), "kind": t.kind,
                                                       "target_kind": t.target_kind, "target_id": t.target_id,
                                                       "evidence_id": evidence_id,
                                                       "decision_id": str(t.created_by_decision_id)
                                                       if t.created_by_decision_id else None},
               aggregate_id=str(t.id))
    await s.commit()
    await kick_relay()
    if t.kind == TaskKind.CLOSURE_AUDIT.value:
        await _post_audit_result(t)
    return _task_dict(t)


async def _post_audit_result(t: VolunteerTask) -> None:
    """Best-effort HTTP call to M2's route (same app in dev). M2 also consumes audit.recorded, so a failure here
    loses nothing."""
    import httpx

    from app.main import app

    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://internal") as c:
            await c.post(f"/v1/audits/{t.audit_id}/result", json={"still_broken": t.result.get("still_broken"),
                                                                  "auditor_id": t.result.get("auditor_id")},
                         headers={"X-CT-Internal": "m1"}, timeout=5)
    except Exception:
        pass


router.include_router(ingest_r)
router.include_router(channels_r)
router.include_router(media_r)
router.include_router(tasks_r)
