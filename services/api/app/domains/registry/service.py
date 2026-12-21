"""OWNER: M1. Registry service: asset CRUD helpers, short-code allocation, passport composition."""
from __future__ import annotations

import uuid
from collections import Counter
from datetime import datetime, timedelta
from typing import Any

from civictrack_contracts import AssetClass, AssetOut, GeoPoint, TicketState
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import utcnow
from app.core.models import LedgerEntryRow
from app.domains.registry.models import Asset, Panchayat, Technician
from app.domains.registry.qr import keypad_digits, short_code_for


class RegistryError(ValueError):
    pass


def asset_out(a: Asset) -> AssetOut:
    return AssetOut(id=a.id, asset_class=AssetClass(a.asset_class), name=a.name, geom=GeoPoint(lon=a.lon, lat=a.lat),
                    install_date=a.install_date, panchayat_id=a.panchayat_id, block_id=a.block_id,
                    source_type=a.source_type, source_ref=a.source_ref)


async def allocate_short_code(s: AsyncSession, asset_id: uuid.UUID, taken: set[str] | None = None) -> str:
    for attempt in range(50):
        code = short_code_for(asset_id, attempt)
        if taken is not None and code in taken:
            continue
        if (await s.execute(select(Asset.id).where(Asset.short_code == code))).first() is None:
            if taken is not None:
                taken.add(code)
            return code
    raise RegistryError("could not allocate a unique short code")


async def create_asset(s: AsyncSession, *, asset_class: str, name: str, lon: float, lat: float, panchayat_id: str,
                       install_date: datetime | None = None, source_type: str | None = None,
                       source_ref: str | None = None, asset_id: uuid.UUID | None = None,
                       taken_codes: set[str] | None = None) -> Asset:
    p = await s.get(Panchayat, panchayat_id)
    if p is None:
        raise RegistryError(f"unknown panchayat_id {panchayat_id}")
    aid = asset_id or uuid.uuid4()
    code = await allocate_short_code(s, aid, taken_codes)
    a = Asset(id=aid, asset_class=AssetClass(asset_class).value, name=name, lon=lon, lat=lat,
              install_date=install_date, district_id=p.district_id, block_id=p.block_id, panchayat_id=p.id,
              source_type=source_type, source_ref=source_ref, short_code=code, ivr_digits=keypad_digits(code))
    s.add(a)
    return a


# ------------------------------------------------------------------------------------------------ passport
def _local_stats(tickets: list[Any], now: datetime) -> dict[str, Any]:
    """Fallback MTBF/MTTR when M2's ct_belief.reliability.asset_stats is not available yet.
    MTTR = mean(closed_at - opened_at) over closed tickets; MTBF = mean gap between consecutive failures."""
    closed = [t for t in tickets if t.closed_at]
    mttr = (sum((t.closed_at - t.opened_at).total_seconds() for t in closed) / len(closed) / 3600) if closed else None
    opens = sorted(t.opened_at for t in tickets)
    gaps = [(b - a).total_seconds() / 3600 for a, b in zip(opens, opens[1:], strict=False)]
    mtbf = sum(gaps) / len(gaps) if gaps else None
    down = sum(((t.closed_at or now) - t.opened_at).total_seconds() for t in tickets) / 3600
    return {"mtbf_h": mtbf, "mttr_h": mttr, "downtime_h": down}


def recurring_failure(tickets: list[Any], now: datetime) -> bool:
    """>= 3 tickets with the same fault_code opened in the last 90 days."""
    recent = Counter(t.fault_code for t in tickets if t.opened_at >= now - timedelta(days=90))
    return any(n >= 3 for n in recent.values())


async def passport(s: AsyncSession, asset: Asset) -> dict[str, Any]:
    from app.domains.channels.models import Evidence
    from app.domains.ticketing.models import Ticket, TicketEvent

    now = utcnow()
    ts = list((await s.execute(select(Ticket).where(Ticket.asset_id == asset.id).order_by(Ticket.opened_at)))
              .scalars().all())
    tids = [t.id for t in ts]
    events = (await s.execute(select(TicketEvent).where(TicketEvent.ticket_id.in_(tids))
                              .order_by(TicketEvent.ticket_id, TicketEvent.seq))).scalars().all() if tids else []
    by_ticket: dict[uuid.UUID, list[dict[str, Any]]] = {}
    for e in events:
        by_ticket.setdefault(e.ticket_id, []).append({"seq": e.seq, "kind": e.kind, "from_state": e.from_state,
                                                      "to_state": e.to_state, "at": e.at.isoformat(),
                                                      "actor": e.actor, "reason": e.reason})
    proofs = (await s.execute(select(Evidence).where(Evidence.ticket_id.in_(tids),
                                                     Evidence.kind == "technician_proof"))).scalars().all() if tids else []
    parts = sorted({p for e in proofs for p in (e.value or {}).get("parts", [])})
    tech_ids = {t.claimed_by_technician_id or t.assigned_technician_id for t in ts} - {None}
    techs = (await s.execute(select(Technician).where(Technician.id.in_(tech_ids)))).scalars().all() if tech_ids else []
    outcomes = Counter(t.state for t in ts if t.state in (TicketState.VERIFIED_CLOSED, TicketState.UNVERIFIED_CLOSED))
    outcomes.update({"reopened": sum(1 for e in events if e.to_state == TicketState.REOPENED)})

    stats: dict[str, Any] | None = None
    source = "m1_fallback"
    try:  # M2 library call (Interfaces you call: ct_belief.reliability.asset_stats)
        from ct_belief.reliability import asset_stats

        stats = asset_stats([{"opened_at": t.opened_at, "closed_at": t.closed_at, "fault_code": t.fault_code,
                              "state": t.state} for t in ts], install_date=asset.install_date, now=now)
        source = "ct_belief"
    except Exception:
        stats = None
    if not stats:
        stats = _local_stats(ts, now)
    local = _local_stats(ts, now)

    ledger = (await s.execute(select(LedgerEntryRow).where(LedgerEntryRow.ref_id.in_([str(t) for t in tids]))
                              .order_by(LedgerEntryRow.seq))).scalars().all() if tids else []
    return {
        "asset": asset_out(asset).model_dump(mode="json") | {"short_code": asset.short_code},
        "tickets": [{"id": str(t.id), "state": t.state, "fault_code": t.fault_code, "opened_at": t.opened_at.isoformat(),
                     "closed_at": t.closed_at.isoformat() if t.closed_at else None,
                     "escalation_level": t.escalation_level, "delay_cause": t.delay_cause,
                     "events": by_ticket.get(t.id, [])} for t in ts],
        "parts": parts,
        "technicians": sorted(k.name for k in techs),
        "verification_outcomes": dict(outcomes),
        "downtime_h": round(float(stats.get("downtime_h", local["downtime_h"]) or 0.0), 3),
        "mtbf_h": stats.get("mtbf_h"),
        "mttr_h": stats.get("mttr_h"),
        "recurring_failure": recurring_failure(ts, now),
        "ledger_proofs": [{"seq": e.seq, "kind": e.kind, "ref_id": e.ref_id, "hash": e.hash,
                           "payload_hash": e.payload_hash} for e in ledger],
        "reliability_source": source,
    }
