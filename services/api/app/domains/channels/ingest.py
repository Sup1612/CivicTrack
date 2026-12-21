"""OWNER: M1. Evidence ingestion pipeline (§5.4). ONLY this module writes the `evidence` table.

Public service function for other members (M3 calls it for signal samples / satellite change):

    from app.domains.channels.ingest import record_evidence
    out: EvidenceOut = await record_evidence(EvidenceIn(...), integrity_override=None)

Steps: validate (contract model, extra=forbid) -> idempotency on client_event_id (replay returns the original) ->
consent gate (signal/photo) -> integrity weight + flags -> persist (+ sha256 of the canonical row) ->
outbox evidence.added (+ report.received) -> report dedupe/ticket creation."""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from civictrack_contracts import Channel, EvidenceIn, EvidenceKind, EvidenceOut, FaultCode, GeoPoint, Vote
from civictrack_contracts.events import EventName
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto import sha256_hex
from app.core.db import sessionmaker, utcnow
from app.core.events import emit, kick_relay
from app.core.ledger import payload_to_bytes
from app.core.security import Principal
from app.core.telemetry import EVIDENCE
from app.domains.channels import integrity
from app.domains.channels.models import Evidence, IdempotencyKey
from app.domains.registry.models import Asset, Consent, MediaObject, Rater, Technician
from app.domains.ticketing import service as tickets
from app.domains.ticketing.models import Ticket

__all__ = ["record_evidence", "ingest", "IngestResult", "ConsentRequired", "TargetNotFound", "evidence_out"]

CONSENT_KINDS = {EvidenceKind.SIGNAL_SAMPLE: "signal_sample", EvidenceKind.VOLUNTEER_PHOTO: "photo"}


class ConsentRequired(PermissionError):
    pass


class TargetNotFound(LookupError):
    pass


class BadMedia(ValueError):
    pass


@dataclass
class IngestResult:
    evidence: EvidenceOut
    replay: bool = False
    ticket_id: uuid.UUID | None = None
    ticket_created: bool = False


def evidence_out(e: Evidence) -> EvidenceOut:
    target: dict[str, Any] = {"ticket_id": None, "asset_id": None, "edge_id": None, "cell_id": None}
    target[f"{e.target_kind}_id"] = getattr(e, f"{e.target_kind}_id")
    return EvidenceOut(
        id=e.id, client_event_id=e.client_event_id, kind=EvidenceKind(e.kind), rater_id=e.rater_id,
        channel=Channel(e.channel), geom=GeoPoint(lon=e.lon, lat=e.lat) if e.lon is not None and e.lat is not None else None,
        gps_accuracy_m=e.gps_accuracy_m, t=e.t, vote=Vote(e.vote) if e.vote else None, value=e.value or {},
        media_ids=[uuid.UUID(m) for m in e.media_ids or []], received_at=e.received_at,
        integrity_weight=e.integrity_weight, flags=list(e.flags or []), cluster_key=e.cluster_key, hash=e.hash,
        **target,
    )


def _row_hash(e: Evidence) -> str:
    return sha256_hex(payload_to_bytes({
        "id": str(e.id), "client_event_id": e.client_event_id, "kind": e.kind, "target_kind": e.target_kind,
        "ticket_id": str(e.ticket_id) if e.ticket_id else None, "asset_id": str(e.asset_id) if e.asset_id else None,
        "edge_id": str(e.edge_id) if e.edge_id else None, "cell_id": e.cell_id,
        "rater_id": str(e.rater_id) if e.rater_id else None, "channel": e.channel, "lon": e.lon, "lat": e.lat,
        "gps_accuracy_m": e.gps_accuracy_m, "t": e.t.isoformat(), "vote": e.vote, "value": e.value,
        "media_ids": e.media_ids, "integrity_weight": e.integrity_weight, "flags": e.flags,
        "cluster_key": e.cluster_key, "received_at": e.received_at.isoformat(),
    }))


async def _check_consent(s: AsyncSession, ev: EvidenceIn, purpose: str, rater_id: uuid.UUID | None,
                         device_id: str | None) -> None:
    raw = ev.value.get("consent_id")
    try:
        cid = uuid.UUID(str(raw))
    except (TypeError, ValueError) as e:
        raise ConsentRequired(f"{purpose} evidence needs a valid consent_id") from e
    c = await s.get(Consent, cid)
    if c is None or c.revoked_at is not None or c.purpose != purpose:
        raise ConsentRequired(f"consent {cid} is missing, revoked or not for {purpose}")
    owner_ok = (rater_id is not None and c.rater_id == rater_id) or (
        device_id is not None and c.device_id is not None and str(c.device_id) == device_id)
    if (rater_id or device_id) and not owner_ok:
        raise ConsentRequired("consent belongs to someone else")


async def _resolve_target(s: AsyncSession, ev: EvidenceIn) -> tuple[Asset | None, Ticket | None]:
    if ev.ticket_id:
        t = await s.get(Ticket, ev.ticket_id)
        if t is None:
            raise TargetNotFound(f"ticket {ev.ticket_id}")
        return await s.get(Asset, t.asset_id), t
    if ev.asset_id:
        a = await s.get(Asset, ev.asset_id)
        if a is None:
            raise TargetNotFound(f"asset {ev.asset_id}")
        return a, None
    return None, None


async def _replay(s: AsyncSession, key: str) -> IngestResult | None:
    k = await s.get(IdempotencyKey, key)
    if k is None:
        return None
    e = (await s.execute(select(Evidence).where(Evidence.id == k.ref_id))).scalar_one()
    return IngestResult(evidence_out(e), replay=True, ticket_id=e.ticket_id)


async def ingest(s: AsyncSession, ev: EvidenceIn, *, principal: Principal | None = None,
                 device_id: str | None = None, integrity_override: float | tuple[float, list[str]] | None = None,
                 entered_by: str | None = None) -> IngestResult:
    """Core pipeline inside the caller's transaction (caller commits)."""
    replay = await _replay(s, ev.client_event_id)
    if replay:
        return replay

    rater_id = ev.rater_id
    if principal is not None and principal.kind == "citizen":
        rater_id = principal.id  # never trust a client-supplied rater id
        device_id = device_id or principal.device_id
    if principal is not None and principal.is_staff and entered_by is None and ev.channel == Channel.PANCHAYAT_CONSOLE:
        entered_by = principal.actor

    asset, ticket = await _resolve_target(s, ev)

    # consent gate: signal samples and photos (any citizen evidence that carries media)
    purpose = CONSENT_KINDS.get(ev.kind)
    if purpose is None and ev.media_ids and (principal is None or principal.kind == "citizen"):
        purpose = "photo"
    if purpose is not None:
        await _check_consent(s, ev, purpose, rater_id, device_id)
    for mid in ev.media_ids:
        m = await s.get(MediaObject, mid)
        if m is None or m.status in ("rejected", "deleted"):
            raise BadMedia(f"media {mid} unknown or rejected")

    # integrity
    res = integrity.IntegrityResult(cluster_key=integrity.base_cluster_key(device_id, str(rater_id) if rater_id else None))
    if integrity_override is not None:
        w, fl = integrity_override if isinstance(integrity_override, tuple) else (integrity_override, [])
        res.weight, res.flags = float(w), list(fl)
    else:
        w, flag, _ = integrity.gps_weight(ev.channel, ev.geom.lon if ev.geom else None,
                                          ev.geom.lat if ev.geom else None, ev.gps_accuracy_m,
                                          asset.lon if asset else None, asset.lat if asset else None)
        if flag:
            res.down(w, flag)
        if await integrity.rate_limited(ev.kind, device_id, str(rater_id) if rater_id else None):
            res.down(0.1, "rate_limited")
        rater = await s.get(Rater, rater_id) if rater_id else None
        if ev.kind == EvidenceKind.CITIZEN_CONFIRMATION:
            target_key = str(ev.ticket_id or ev.asset_id)
            pan = (rater.panchayat_id if rater else None) or (asset.panchayat_id if asset else None)
            if rater and await integrity.phone_prefix_linked(rater.phone_prefix, pan, target_key, res.cluster_key):
                res.cluster_key = f"{res.cluster_key or 'anon'}|pfx:{rater.phone_prefix}"
                res.down(res.weight, "linked_device")
            if ticket is not None and rater_id is not None and ticket.reporter_rater_id == rater_id:
                res.down(res.weight, "reporter_linked")
            if principal is not None and principal.role == "technician":
                res.down(res.weight, "tech_linked")
            elif ticket is not None and principal is not None and principal.is_staff:
                tech = await s.get(Technician, ticket.claimed_by_technician_id) if ticket.claimed_by_technician_id else None
                if tech is not None and tech.user_id == principal.id:
                    res.down(res.weight, "tech_linked")

    # report dedupe / ticket creation
    ticket_created = False
    if ev.kind == EvidenceKind.CITIZEN_REPORT and asset is not None and ticket is None:
        ticket = await tickets.open_ticket_for_asset(s, asset.id)
        if ticket is None:
            fc = ev.value.get("fault_code", FaultCode.OTHER.value)
            ticket = await tickets.open_ticket(s, asset, fc if fc in FaultCode.__members__.values() else "OTHER",
                                               actor=principal.actor if principal else f"channel:{ev.channel}",
                                               reporter_rater_id=rater_id)
            ticket_created = True
        elif "duplicate_report" not in res.flags:
            res.flags.append("duplicate_report")

    target_kind = "ticket" if ev.ticket_id else "asset" if ev.asset_id else "edge" if ev.edge_id else "cell"
    now = utcnow()
    e = Evidence(id=uuid.uuid4(), client_event_id=ev.client_event_id, kind=ev.kind.value, target_kind=target_kind,
                 ticket_id=ticket.id if ticket else None, asset_id=asset.id if asset else ev.asset_id,
                 edge_id=ev.edge_id, cell_id=ev.cell_id, rater_id=rater_id, channel=ev.channel.value,
                 lon=ev.geom.lon if ev.geom else None, lat=ev.geom.lat if ev.geom else None,
                 gps_accuracy_m=ev.gps_accuracy_m, t=ev.t, vote=ev.vote.value if ev.vote else None,
                 value=dict(ev.value), media_ids=[str(m) for m in ev.media_ids], integrity_weight=round(res.weight, 4),
                 flags=res.flags, cluster_key=res.cluster_key, entered_by=entered_by, received_at=now, hash="")
    e.hash = _row_hash(e)
    s.add(e)
    s.add(IdempotencyKey(key=ev.client_event_id, scope="evidence", ref_id=e.id))
    await s.flush()

    tk, tid = (("ticket", str(ticket.id)) if target_kind == "ticket" and ticket
               else (target_kind, str(getattr(ev, f"{target_kind}_id"))))
    await emit(s, EventName.EVIDENCE_ADDED, {"evidence_id": str(e.id), "kind": e.kind, "target_kind": tk,
                                             "target_id": tid, "ticket_id": str(ticket.id) if ticket else None,
                                             "asset_id": str(e.asset_id) if e.asset_id else None,
                                             "vote": e.vote, "channel": e.channel},
               aggregate_id=str(ticket.id) if ticket else tid)
    if ev.kind == EvidenceKind.CITIZEN_REPORT and asset is not None:
        await emit(s, EventName.REPORT_RECEIVED, {"evidence_id": str(e.id), "asset_id": str(asset.id),
                                                  "channel": e.channel, "ticket_id": str(ticket.id) if ticket else None},
                   aggregate_id=str(ticket.id) if ticket else str(asset.id))
    EVIDENCE.labels(e.kind, e.channel).inc()
    return IngestResult(evidence_out(e), replay=False, ticket_id=ticket.id if ticket else None,
                        ticket_created=ticket_created)


async def record_evidence(ev: EvidenceIn, *, integrity_override: float | tuple[float, list[str]] | None = None,
                          session: AsyncSession | None = None, principal: Principal | None = None,
                          device_id: str | None = None) -> EvidenceOut:
    """Public, cross-member entry point. Opens and commits its own transaction unless `session` is given."""
    if session is not None:
        return (await ingest(session, ev, principal=principal, device_id=device_id,
                             integrity_override=integrity_override)).evidence
    async with sessionmaker()() as s:
        try:
            r = await ingest(s, ev, principal=principal, device_id=device_id, integrity_override=integrity_override)
            await s.commit()
        except IntegrityError:  # concurrent duplicate client_event_id
            await s.rollback()
            r = await _replay(s, ev.client_event_id)  # type: ignore[assignment]
            if r is None:
                raise
    await kick_relay()
    return r.evidence
