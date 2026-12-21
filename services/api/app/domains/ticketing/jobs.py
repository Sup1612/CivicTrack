"""OWNER: M1. Scheduled jobs (registered as Celery tasks "ticketing.<name>" by workers/celery_app.py).
Each job is a plain async function named *_job, so it can also be called directly from tests and scripts."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from civictrack_contracts import TicketState
from sqlalchemy import select, text

from app.core.config import settings
from app.core.db import is_postgres, sessionmaker, utcnow
from app.core.events import kick_relay
from app.domains.ticketing import service
from app.domains.ticketing.models import Ticket

BEAT_SCHEDULE: dict[str, dict[str, Any]] = {
    "sla-scan": {"task": "ticketing.sla_scan_job", "schedule": 300.0},
    "verification-window": {"task": "ticketing.verification_window_job", "schedule": 60.0},
    "dispatch": {"task": "ticketing.dispatch_job", "schedule": 900.0},
    "refresh-kpi": {"task": "ticketing.refresh_kpi_job", "schedule": 60.0},
    "retention": {"task": "ticketing.retention_job", "schedule": 86400.0},
    "partitions": {"task": "ticketing.ensure_partitions_job", "schedule": 86400.0},
    "scheduled-messages": {"task": "ticketing.scheduled_messages_job", "schedule": 300.0},
}


async def sla_scan_job(now: datetime | None = None) -> dict[str, int]:
    """Set the overdue flag, escalate one level on each new overdue, refresh priorities."""
    now = now or utcnow()
    n_overdue = n_escalated = 0
    async with sessionmaker()() as s:
        rows = (await s.execute(select(Ticket).where(Ticket.state.in_(service.OPEN_STATE_VALUES)))).scalars().all()
        for t in rows:
            if await service.escalate_overdue(s, t, now):
                n_escalated += 1
            n_overdue += int(t.overdue)
            await service.refresh_priority(s, t, now=now)
        await s.commit()
    return {"open": len(rows), "overdue": n_overdue, "escalated": n_escalated}


async def verification_window_job(now: datetime | None = None) -> dict[str, int]:
    """VERIFYING past window_ends_at with no decision -> UNVERIFIED_CLOSED (silence is not consent)."""
    now = now or utcnow()
    n = 0
    async with sessionmaker()() as s:
        ids = (await s.execute(select(Ticket.id).where(Ticket.state == TicketState.VERIFYING.value,
                                                       Ticket.window_ends_at <= now))).scalars().all()
        for tid in ids:
            t = await service.get_for_update(s, tid)
            if await service.expire_window(s, t, now):
                n += 1
        await s.commit()
    await kick_relay()
    return {"expired": n}


async def dispatch_job(now: datetime | None = None) -> dict[str, Any]:
    from app.domains.ticketing.dispatch_service import run_dispatch

    async with sessionmaker()() as s:
        out = await run_dispatch(s, now=now)
        await s.commit()
    await kick_relay()
    return {"assigned": len(out["assigned"]), "unassigned": len(out["unassigned"]), "cost": out["total_cost"]}


async def refresh_kpi_job() -> dict[str, str]:
    async with sessionmaker()() as s:
        if not is_postgres(s):
            return {"status": "skipped (not postgres)"}
        for v in ("mv_panchayat_kpi", "mv_district_kpi"):
            await s.execute(text(f"REFRESH MATERIALIZED VIEW CONCURRENTLY {v}"))
        await s.commit()
    return {"status": "refreshed"}


async def retention_job(now: datetime | None = None) -> dict[str, int]:
    """Delete raw (encrypted) phones `retention_days` after the rater's last linked ticket closed. phone_hash stays.
    A rater with any open linked ticket, or recent contact without tickets, keeps the phone."""
    from app.domains.registry.models import Rater

    now = now or utcnow()
    cutoff = now - timedelta(days=settings.retention_days)
    wiped = 0
    async with sessionmaker()() as s:
        raters = (await s.execute(select(Rater).where(Rater.phone_enc.is_not(None)))).scalars().all()
        for r in raters:
            ts = (await s.execute(select(Ticket.state, Ticket.closed_at).where(Ticket.reporter_rater_id == r.id))).all()
            if any(st in service.OPEN_STATE_VALUES for st, _ in ts):
                continue
            last_close = max((c for _, c in ts if c is not None), default=None)
            last = last_close if last_close is not None else r.last_seen_at
            if last is not None and last < cutoff:
                r.phone_enc = None
                wiped += 1
        await s.commit()
    return {"wiped": wiped}


async def ensure_partitions_job(months_ahead: int = 3) -> dict[str, Any]:
    """Create monthly evidence partitions ahead of time (PostgreSQL only)."""
    async with sessionmaker()() as s:
        if not is_postgres(s):
            return {"status": "skipped (not postgres)"}
        now = utcnow().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        made = []
        for i in range(months_ahead + 1):
            y, m = now.year + (now.month - 1 + i) // 12, (now.month - 1 + i) % 12 + 1
            y2, m2 = (y + 1, 1) if m == 12 else (y, m + 1)
            name = f"evidence_{y}{m:02d}"
            await s.execute(text(f"CREATE TABLE IF NOT EXISTS {name} PARTITION OF evidence "
                                 f"FOR VALUES FROM ('{y}-{m:02d}-01') TO ('{y2}-{m2:02d}-01')"))
            made.append(name)
        await s.commit()
    return {"partitions": made}


async def scheduled_messages_job(now: datetime | None = None) -> dict[str, int]:
    """Send solicitation SMS that were held back by quiet hours."""
    from app.domains.channels.models import ChannelMessage
    from app.domains.channels.service import message_body, rater_phone
    from app.domains.channels.sms import get_gateway
    from app.domains.registry.models import Rater

    now = now or utcnow()
    sent = 0
    async with sessionmaker()() as s:
        rows = (await s.execute(select(ChannelMessage).where(ChannelMessage.status == "scheduled",
                                                             ChannelMessage.send_after <= now))).scalars().all()
        for m in rows:
            if m.channel == "sms" and m.rater_id:
                r = await s.get(Rater, m.rater_id)
                phone = rater_phone(r) if r else None
                if phone:
                    m.vendor_ref = await get_gateway().send(phone, message_body(m))
                    m.status = "sent"
                    sent += 1
                else:
                    m.status = "failed"
            else:
                m.status = "queued"  # push / ivr callbacks are picked up by their dispatchers
        await s.commit()
    return {"sent": sent}
