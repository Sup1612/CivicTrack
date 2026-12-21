"""OWNER: M1. Channel services shared by the SMS/IVR webhooks, solicitation delivery and volunteer tasks."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import crypto
from app.core.config import settings
from app.core.db import utcnow
from app.domains.channels.models import ChannelMessage
from app.domains.channels.sms import get_gateway
from app.domains.registry.models import Rater


async def rater_for_phone(s: AsyncSession, phone: str, panchayat_id: str | None = None,
                          lang: str | None = None) -> Rater:
    """Find-or-create the pseudonymous rater for a phone. Looks up the current AND previous salt epoch so a 90-day
    salt rotation does not split identities; on match the hash is re-keyed to the current epoch."""
    now = utcnow()
    cur = crypto.phone_hash(phone, now)
    prev = crypto.phone_hash(phone, now - timedelta(days=settings.phone_salt_epoch_days))
    r = (await s.execute(select(Rater).where(Rater.phone_hash.in_([cur, prev])).limit(1))).scalar_one_or_none()
    if r is None:
        r = Rater(id=uuid.uuid4(), phone_hash=cur, phone_prefix=crypto.phone_prefix(phone),
                  phone_enc=crypto.encrypt(crypto.normalise_phone(phone)), panchayat_id=panchayat_id,
                  preferred_lang=lang or "kn")
        s.add(r)
        await s.flush()
    else:
        r.phone_hash = cur
        r.last_seen_at = now
        if r.phone_enc is None:  # re-contact after retention wiped the number
            r.phone_enc = crypto.encrypt(crypto.normalise_phone(phone))
        if lang and not r.preferred_lang:
            r.preferred_lang = lang
    return r


def rater_phone(r: Rater) -> str | None:
    return crypto.decrypt(r.phone_enc) if r.phone_enc else None


def log_message(s: AsyncSession, *, channel: str, direction: str, body: str, purpose: str = "general",
                rater_id: uuid.UUID | None = None, ticket_id: uuid.UUID | None = None, lang: str | None = None,
                status: str = "queued", send_after: datetime | None = None,
                vendor_ref: str | None = None) -> ChannelMessage:
    m = ChannelMessage(id=uuid.uuid4(), channel=channel, direction=direction, purpose=purpose, rater_id=rater_id,
                       ticket_id=ticket_id, body_enc=crypto.encrypt(body), lang=lang, status=status,
                       send_after=send_after, vendor=get_gateway().name, vendor_ref=vendor_ref)
    s.add(m)
    return m


def message_body(m: ChannelMessage) -> str:
    return crypto.decrypt(m.body_enc) if m.body_enc else ""


def in_quiet_hours(now: datetime) -> bool:
    local = now.astimezone(timezone(timedelta(minutes=settings.local_tz_offset_min)))
    return local.hour >= 21 or local.hour < 7


def next_allowed(now: datetime) -> datetime:
    """Next 07:00 local time (quiet hours are 21:00-07:00)."""
    tz = timezone(timedelta(minutes=settings.local_tz_offset_min))
    local = now.astimezone(tz)
    target = local.replace(hour=7, minute=0, second=0, microsecond=0)
    if local.hour >= 7:
        target += timedelta(days=1)
    return target.astimezone(UTC)


async def send_sms(s: AsyncSession, rater: Rater, body: str, *, purpose: str, ticket_id: uuid.UUID | None = None,
                   now: datetime | None = None, respect_quiet_hours: bool = False) -> ChannelMessage:
    now = now or utcnow()
    phone = rater_phone(rater)
    if respect_quiet_hours and in_quiet_hours(now):
        return log_message(s, channel="sms", direction="out", body=body, purpose=purpose, rater_id=rater.id,
                           ticket_id=ticket_id, lang=rater.preferred_lang, status="scheduled",
                           send_after=next_allowed(now))
    if phone is None:
        return log_message(s, channel="sms", direction="out", body=body, purpose=purpose, rater_id=rater.id,
                           ticket_id=ticket_id, lang=rater.preferred_lang, status="failed")
    ref = await get_gateway().send(phone, body)
    return log_message(s, channel="sms", direction="out", body=body, purpose=purpose, rater_id=rater.id,
                       ticket_id=ticket_id, lang=rater.preferred_lang, status="sent", vendor_ref=ref)


async def solicitations_sent(s: AsyncSession, rater_id: uuid.UUID, ticket_id: uuid.UUID) -> int:
    return int((await s.execute(select(func.count()).select_from(ChannelMessage).where(
        ChannelMessage.rater_id == rater_id, ChannelMessage.ticket_id == ticket_id,
        ChannelMessage.purpose == "solicitation", ChannelMessage.direction == "out"))).scalar() or 0)
