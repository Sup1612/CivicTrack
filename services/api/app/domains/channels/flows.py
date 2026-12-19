"""OWNER: M1. Inbound SMS and IVR flows -> evidence through ingest() (channel=sms|ivr, no GPS by nature)."""
from __future__ import annotations

import uuid
from typing import Any

from civictrack_contracts import Channel, EvidenceIn, EvidenceKind, FaultCode, TicketState, Vote
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import crypto
from app.core.db import utcnow
from app.domains.channels import ivr
from app.domains.channels.ingest import ingest
from app.domains.channels.models import ChannelMessage
from app.domains.channels.service import log_message, rater_for_phone, send_sms
from app.domains.channels.sms import InboundSms, parse, prompt
from app.domains.registry.models import Asset, Rater
from app.domains.registry.qr import normalise_short_code
from app.domains.ticketing.models import Ticket
from app.domains.ticketing.service import open_ticket_for_asset


def _short(tid: uuid.UUID | str | None) -> str:
    return str(tid)[:8].upper() if tid else "-"


async def _evidence(s: AsyncSession, *, kind: EvidenceKind, channel: Channel, rater: Rater, cid: str,
                    asset: Asset, ticket: Ticket | None, vote: Vote | None = None,
                    fault: FaultCode | None = None) -> Any:
    target: dict[str, Any] = {"ticket_id": ticket.id} if (ticket is not None and kind != EvidenceKind.CITIZEN_REPORT) \
        else {"asset_id": asset.id}
    value = {"fault_code": fault.value} if fault else {}
    ev = EvidenceIn(client_event_id=cid, kind=kind, rater_id=rater.id, channel=channel, t=utcnow(), vote=vote,
                    value=value, **target)
    return await ingest(s, ev)


async def handle_sms(s: AsyncSession, msg: InboundSms) -> dict[str, Any]:
    cmd = parse(msg.text)
    rater = await rater_for_phone(s, msg.sender, lang=cmd.lang)
    log_message(s, channel="sms", direction="in", body=msg.text, purpose="inbound", rater_id=rater.id, lang=cmd.lang,
                status="delivered", vendor_ref=msg.vendor_ref)
    lang = cmd.lang if cmd.lang != "en" else (rater.preferred_lang if rater.preferred_lang == "en" else "en")
    if cmd.action == "invalid":
        await send_sms(s, rater, prompt(lang, "sms.help"), purpose="help")
        return {"action": "help", "lang": lang}
    assert cmd.code is not None
    asset = (await s.execute(select(Asset).where(Asset.short_code == normalise_short_code(cmd.code)))
             ).scalar_one_or_none()
    if asset is None:
        await send_sms(s, rater, prompt(lang, "sms.unknown_code", code=cmd.code), purpose="help")
        return {"action": "unknown_code", "code": cmd.code}
    if rater.panchayat_id is None:
        rater.panchayat_id = asset.panchayat_id
    cid = f"sms-vendor:{msg.vendor_ref}" if msg.vendor_ref else \
        f"sms:{crypto.sha256_hex(f'{rater.id}|{msg.text}|{utcnow():%Y%m%d%H%M}')[:24]}"
    ticket = await open_ticket_for_asset(s, asset.id)
    if cmd.action == "report" or (cmd.action == "broken" and ticket is None):
        r = await _evidence(s, kind=EvidenceKind.CITIZEN_REPORT, channel=Channel.SMS, rater=rater, cid=cid,
                            asset=asset, ticket=None, fault=cmd.fault_code or FaultCode.OTHER)
        key = "sms.ack_report" if r.ticket_created else "sms.ack_existing"
        await send_sms(s, rater, prompt(lang, key, code=asset.short_code, ticket=_short(r.ticket_id)), purpose="ack",
                       ticket_id=r.ticket_id)
        return {"action": "report", "ticket_id": str(r.ticket_id), "evidence_id": str(r.evidence.id),
                "ticket_created": r.ticket_created, "replay": r.replay}
    vote = Vote.WORKS if cmd.action == "works" else Vote.BROKEN
    r = await _evidence(s, kind=EvidenceKind.CITIZEN_CONFIRMATION, channel=Channel.SMS, rater=rater, cid=cid,
                        asset=asset, ticket=ticket, vote=vote)
    await send_sms(s, rater, prompt(lang, "sms.ack_vote", code=asset.short_code), purpose="ack",
                   ticket_id=ticket.id if ticket else None)
    return {"action": "vote", "vote": vote.value, "ticket_id": str(ticket.id) if ticket else None,
            "evidence_id": str(r.evidence.id), "replay": r.replay}


# ---------------------------------------------------------------------------------------------------- IVR
async def _bound_ticket(s: AsyncSession, rater: Rater) -> Ticket | None:
    """A VERIFYING ticket this caller reported or was asked about."""
    t = (await s.execute(select(Ticket).where(Ticket.reporter_rater_id == rater.id,
                                              Ticket.state == TicketState.VERIFYING.value)
                         .order_by(Ticket.claimed_at.desc()).limit(1))).scalar_one_or_none()
    if t:
        return t
    solicited = (await s.execute(select(ChannelMessage.ticket_id).where(
        ChannelMessage.rater_id == rater.id, ChannelMessage.purpose == "solicitation",
        ChannelMessage.ticket_id.is_not(None)).order_by(ChannelMessage.created_at.desc()).limit(5))).scalars().all()
    for tid in solicited:
        t = await s.get(Ticket, tid)
        if t is not None and t.state == TicketState.VERIFYING.value:
            return t
    return None


def _reply(sess: ivr.IvrSession, key: str, hangup: bool = False, **kw: Any) -> ivr.IvrReply:
    return ivr.IvrReply(sid=sess.sid, stage=sess.stage, prompt_key=key, text=prompt(sess.lang, key, **kw),
                        hangup=hangup, data=kw)


async def _menu_prompt(s: AsyncSession, sess: ivr.IvrSession) -> ivr.IvrReply:
    if sess.ticket_id:
        return _reply(sess, "ivr.menu_ticket", code=sess.short_code or "")
    return _reply(sess, "ivr.menu")


async def ivr_missed_call(s: AsyncSession, phone: str) -> ivr.IvrReply:
    rater = await rater_for_phone(s, phone)
    log_message(s, channel="ivr", direction="in", body="missed_call", purpose="inbound", rater_id=rater.id,
                status="delivered")
    sess = ivr.IvrSession(sid=ivr.new_sid(), rater_id=str(rater.id), lang=rater.preferred_lang or "kn")
    t = await _bound_ticket(s, rater)
    if t is not None:
        a = await s.get(Asset, t.asset_id)
        sess.ticket_id, sess.asset_id, sess.short_code = str(t.id), str(t.asset_id), a.short_code if a else None
    log_message(s, channel="ivr", direction="out", body=f"callback {sess.sid}", purpose="callback",
                rater_id=rater.id, ticket_id=t.id if t else None, status="sent")
    return await ivr_answered(s, sess)


async def ivr_callback_for_ticket(s: AsyncSession, rater: Rater, ticket: Ticket) -> ivr.IvrSession:
    a = await s.get(Asset, ticket.asset_id)
    sess = ivr.IvrSession(sid=ivr.new_sid(), rater_id=str(rater.id), lang=rater.preferred_lang or "kn",
                          ticket_id=str(ticket.id), asset_id=str(ticket.asset_id),
                          short_code=a.short_code if a else None, purpose="solicitation")
    await ivr.save(sess)
    return sess


async def ivr_answered(s: AsyncSession, sess: ivr.IvrSession) -> ivr.IvrReply:
    sess.stage = "menu" if sess.asset_id else "enter_code"
    await ivr.save(sess)
    if sess.stage == "menu":
        return await _menu_prompt(s, sess)
    return _reply(sess, "ivr.enter_code")


async def ivr_input(s: AsyncSession, sid: str, digits: str) -> ivr.IvrReply:
    sess = await ivr.load(sid)
    if sess is None:
        return ivr.IvrReply(sid=sid, stage="done", prompt_key="ivr.goodbye", text=prompt("en", "ivr.goodbye"),
                            hangup=True)
    digits = digits.strip().rstrip("#")
    sess.history.append(digits)
    rater = await s.get(Rater, uuid.UUID(sess.rater_id))
    assert rater is not None
    if sess.stage == "callback_queued":
        return await ivr_answered(s, sess)
    if sess.stage == "enter_code":
        cands = (await s.execute(select(Asset).where(Asset.ivr_digits == digits))).scalars().all()
        if len(cands) > 1 and rater.panchayat_id:
            cands = [a for a in cands if a.panchayat_id == rater.panchayat_id] or cands
        if len(cands) != 1:
            sess.attempts += 1
            await ivr.save(sess)
            if sess.attempts >= 3:
                sess.stage = "done"
                await ivr.save(sess)
                return _reply(sess, "ivr.goodbye", hangup=True)
            return _reply(sess, "ivr.bad_code")
        a = cands[0]
        sess.asset_id, sess.short_code, sess.stage = str(a.id), a.short_code, "menu"
        if rater.panchayat_id is None:
            rater.panchayat_id = a.panchayat_id
        await ivr.save(sess)
        return await _menu_prompt(s, sess)
    if sess.stage == "menu":
        if digits == "9":
            return await _menu_prompt(s, sess)
        if digits not in ("1", "2", "3") or (digits == "1" and sess.ticket_id and sess.purpose == "solicitation"):
            return _reply(sess, "ivr.invalid")
        asset = await s.get(Asset, uuid.UUID(sess.asset_id)) if sess.asset_id else None
        assert asset is not None
        ticket = await s.get(Ticket, uuid.UUID(sess.ticket_id)) if sess.ticket_id else await open_ticket_for_asset(s, asset.id)
        cid = f"ivr:{sess.sid}:{len(sess.history)}"
        sess.stage = "done"
        await ivr.save(sess)
        if digits == "1" or (digits == "3" and ticket is None):
            r = await _evidence(s, kind=EvidenceKind.CITIZEN_REPORT, channel=Channel.IVR, rater=rater, cid=cid,
                                asset=asset, ticket=None, fault=FaultCode.OTHER)
            return _reply(sess, "ivr.thanks_report", hangup=True, ticket=_short(r.ticket_id))
        vote = Vote.WORKS if digits == "2" else Vote.BROKEN
        await _evidence(s, kind=EvidenceKind.CITIZEN_CONFIRMATION, channel=Channel.IVR, rater=rater, cid=cid,
                        asset=asset, ticket=ticket, vote=vote)
        return _reply(sess, "ivr.thanks_vote", hangup=True)
    return _reply(sess, "ivr.goodbye", hangup=True)
