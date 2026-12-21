"""OWNER: M1. Server-Sent Events bridge for M4: tails the Redis stream (XREAD, no consumer group) and forwards a
whitelist of events, role-filtered. The SSE `id` is the Redis stream id, so `Last-Event-ID` resumes exactly."""
from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

from civictrack_contracts import Role
from civictrack_contracts.events import EventName

from app.core.events import STREAM, _decode
from app.core.redis import get_redis
from app.core.security import Principal

WHITELIST = frozenset({EventName.TICKET_STATE_CHANGED, EventName.CERTIFICATE_PUBLISHED, EventName.DECISION_CREATED,
                       EventName.REACHABILITY_UPDATED})
# who sees what: citizens/water mitras only ticket changes; officers everything in the whitelist
ROLE_EVENTS: dict[Role, frozenset[EventName]] = {
    Role.CITIZEN: frozenset({EventName.TICKET_STATE_CHANGED}),
    Role.WATER_MITRA: frozenset({EventName.TICKET_STATE_CHANGED}),
    Role.TECHNICIAN: frozenset({EventName.TICKET_STATE_CHANGED}),
}
REPLAY_MAX = 1000


def allowed(p: Principal, name: str, payload: dict[str, Any]) -> bool:
    try:
        ev = EventName(name)
    except ValueError:
        return False
    if ev not in WHITELIST or ev not in ROLE_EVENTS.get(p.role, WHITELIST):
        return False
    if p.role == Role.PANCHAYAT_OFFICER and p.panchayat_id and ev == EventName.TICKET_STATE_CHANGED:
        return payload.get("panchayat_id") in (None, p.panchayat_id)
    return True


def format_sse(sid: str, name: str, payload: dict[str, Any]) -> str:
    return f"id: {sid}\nevent: {name}\ndata: {json.dumps(payload, default=str)}\n\n"


async def stream(p: Principal, last_event_id: str | None, heartbeat_s: float = 15.0,
                 block_ms: int = 5000, once: bool = False) -> AsyncIterator[str]:
    r = get_redis()
    cursor = last_event_id or "$"
    if last_event_id:  # replay what was missed (bounded)
        resp = await r.xrange(STREAM, min=f"({last_event_id}", max="+", count=REPLAY_MAX)
        for sid, fields in resp:
            sid = sid.decode() if isinstance(sid, bytes) else sid
            env = _decode(fields)
            cursor = sid
            if allowed(p, env["name"], env["payload"]):
                yield format_sse(sid, env["name"], env["payload"])
    elif cursor == "$":
        last = await r.xrevrange(STREAM, count=1)
        cursor = (last[0][0].decode() if isinstance(last[0][0], bytes) else last[0][0]) if last else "0-0"
    yield ": connected\n\n"
    while True:
        resp = await r.xread({STREAM: cursor}, count=100, block=block_ms)
        if not resp:
            yield ": keep-alive\n\n"
        for _s, msgs in resp or []:
            for sid, fields in msgs:
                sid = sid.decode() if isinstance(sid, bytes) else sid
                cursor = sid
                env = _decode(fields)
                if allowed(p, env["name"], env["payload"]):
                    yield format_sse(sid, env["name"], env["payload"])
        if once:
            return
        await asyncio.sleep(0)
