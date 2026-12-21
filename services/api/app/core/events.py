"""OWNER: M1. Redis Streams event bus with a transactional outbox.

Producing (M1 code):  `emit(session, name, payload)` writes an `outbox` row in the SAME transaction as the state
change. `relay_outbox()` (run by the consumers-m1 process every 200 ms, and kicked by the API after commit) XADDs
unpublished rows in id order -> per-ticket order is preserved and nothing is lost if Redis is down (M1-V26).
Producing (M2/M3 without an outbox): `publish(name, payload)` XADDs directly (validated against EVENT_CONTRACT).

Consuming: handlers register with `@on_event("m2", EventName.X)` inside `app/domains/<d>/consumer.py`.
`consume_forever(member)` runs XREADGROUP on group cg.<member>, dedupes on event_id via `processed_events`, retries
up to MAX_ATTEMPTS, then moves the message to `ct.events.dlq`. Handlers get the payload dict; the full envelope
is available through `current_event.get()`.

Stream message fields: name, payload(json), event_id, occurred_at, trace_id."""
from __future__ import annotations

import asyncio
import contextvars
import json
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

import structlog
from civictrack_contracts.events import EVENT_CONTRACT, EventName
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.redis import get_redis

STREAM = "ct.events"
DLQ = "ct.events.dlq"
MAX_ATTEMPTS = 5
Handler = Callable[[dict[str, Any]], Awaitable[None]]
_HANDLERS: dict[tuple[str, EventName], list[Handler]] = {}
current_event: contextvars.ContextVar[dict[str, Any]] = contextvars.ContextVar("current_event")
log = structlog.get_logger("events")


def on_event(member: str, name: EventName) -> Callable[[Handler], Handler]:
    """Decorator used in domains/<d>/consumer.py. member in {'m1','m2','m3'}."""
    def deco(fn: Handler) -> Handler:
        _HANDLERS.setdefault((member, name), []).append(fn)
        return fn
    return deco


def handlers_for(member: str) -> dict[EventName, list[Handler]]:
    return {n: h for (m, n), h in _HANDLERS.items() if m == member}


def validate(name: EventName, payload: dict[str, Any]) -> None:
    _, _, required = EVENT_CONTRACT[name]
    missing = [k for k in required if k not in payload]
    if missing:
        raise ValueError(f"{name}: missing payload keys {missing}")


def _jsonable(payload: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = json.loads(json.dumps(payload, default=str))
    return out


def _envelope(name: str, payload: dict[str, Any], event_id: str, occurred_at: datetime,
              trace_id: str | None) -> dict[str, str]:
    return {"name": name, "payload": json.dumps(payload, default=str), "event_id": event_id,
            "occurred_at": occurred_at.isoformat(), "trace_id": trace_id or ""}


async def publish(name: EventName, payload: dict[str, Any], trace_id: str | None = None) -> str:
    """Direct publish (no outbox). Prefer emit() inside a DB transaction."""
    validate(name, payload)
    sid = await get_redis().xadd(STREAM, _envelope(name.value, payload, str(uuid.uuid4()), datetime.now(UTC),
                                                   trace_id))
    return sid.decode() if isinstance(sid, bytes) else str(sid)


async def emit(session: AsyncSession, name: EventName, payload: dict[str, Any], *,
               aggregate_id: str | None = None, trace_id: str | None = None) -> str:
    from app.core.models import Outbox

    validate(name, payload)
    eid = str(uuid.uuid4())
    session.add(Outbox(event_id=eid, name=name.value, payload=_jsonable(payload), aggregate_id=aggregate_id,
                       trace_id=trace_id))
    return eid


_relay_lock = asyncio.Lock()


async def relay_outbox(batch: int = 500) -> int:
    """Push unpublished outbox rows to the stream in id order. Safe to call concurrently (row-level skip-locked on
    PostgreSQL; process-local lock elsewhere). Returns number of rows relayed."""
    from app.core.db import is_postgres, sessionmaker
    from app.core.models import Outbox

    async with _relay_lock, sessionmaker()() as s:
        q = select(Outbox).where(Outbox.published_at.is_(None)).order_by(Outbox.id).limit(batch)
        if is_postgres(s):
            q = q.with_for_update(skip_locked=True)
        rows = (await s.execute(q)).scalars().all()
        n = 0
        r = get_redis()
        for row in rows:
            try:
                sid = await r.xadd(STREAM, _envelope(row.name, row.payload, row.event_id, row.occurred_at,
                                                     row.trace_id))
            except Exception as e:  # Redis down: stop, keep order, retry later
                log.warning("relay_failed", error=str(e))
                break
            row.published_at = datetime.now(UTC)
            row.stream_id = sid.decode() if isinstance(sid, bytes) else str(sid)
            n += 1
        await s.commit()
        return n


async def kick_relay() -> None:
    """Best-effort immediate relay after a commit (low latency for the demo); failures are retried by the loop."""
    try:
        await relay_outbox()
    except Exception as e:
        log.warning("kick_relay_failed", error=str(e))


def _decode(fields: dict[Any, Any]) -> dict[str, Any]:
    d = {(k.decode() if isinstance(k, bytes) else k): (v.decode() if isinstance(v, bytes) else v)
         for k, v in fields.items()}
    d["payload"] = json.loads(d.get("payload") or "{}")
    return d


async def ensure_group(member: str) -> None:
    try:
        await get_redis().xgroup_create(STREAM, f"cg.{member}", id="0", mkstream=True)
    except Exception as e:
        if "BUSYGROUP" not in str(e):
            raise


async def handle_message(member: str, env: dict[str, Any]) -> bool:
    """Run all handlers of `member` for one envelope, exactly once per event_id. Returns True if handled/skipped."""
    from app.core.db import sessionmaker
    from app.core.models import ProcessedEvent

    try:
        name = EventName(env["name"])
    except ValueError:
        return True
    hs = handlers_for(member).get(name, [])
    if not hs:
        return True
    async with sessionmaker()() as s:
        if await s.get(ProcessedEvent, (member, env["event_id"])):
            return True
    tok = current_event.set(env)
    try:
        for h in hs:
            await h(env["payload"])
    finally:
        current_event.reset(tok)
    async with sessionmaker()() as s:
        s.add(ProcessedEvent(member=member, event_id=env["event_id"], name=env["name"]))
        try:
            await s.commit()
        except IntegrityError:
            await s.rollback()
    return True


async def consume_once(member: str, consumer: str = "c1", block_ms: int = 1000, count: int = 50,
                       pending: bool = False) -> int:
    """pending=True re-reads this consumer's own un-acked messages (after a crash/reclaim)."""
    r = get_redis()
    group = f"cg.{member}"
    resp = await r.xreadgroup(group, consumer, {STREAM: "0" if pending else ">"}, count=count,
                              block=None if pending else block_ms)
    n = 0
    for _stream, msgs in resp or []:
        for mid, fields in msgs:
            env = _decode(fields)
            attempts_key = f"ct:attempts:{member}:{env.get('event_id')}"
            try:
                await handle_message(member, env)
                await r.xack(STREAM, group, mid)
                n += 1
            except Exception as e:
                tries = await r.incr(attempts_key)
                await r.expire(attempts_key, 86400)
                log.error("handler_failed", member=member, event_name=env.get("name"), error=str(e), tries=tries)
                if tries >= MAX_ATTEMPTS:
                    await r.xadd(DLQ, {**{k: (json.dumps(v) if k == "payload" else str(v)) for k, v in env.items()},
                                       "member": member, "error": str(e)[:500]})
                    await r.xack(STREAM, group, mid)
    return n


async def reclaim_pending(member: str, consumer: str = "c1", min_idle_ms: int = 30000) -> None:
    """Re-deliver messages a crashed consumer left un-acked."""
    r = get_redis()
    try:
        await r.xautoclaim(STREAM, f"cg.{member}", consumer, min_idle_time=min_idle_ms, start_id="0-0", count=100)
    except Exception:
        pass


async def consume_forever(member: str, consumer: str = "c1") -> None:
    await ensure_group(member)
    loops = 0
    while True:
        try:
            if loops % 30 == 0:  # every ~30 s: take over stale messages, then drain own pending list
                await reclaim_pending(member, consumer)
                await consume_once(member, consumer, pending=True)
            loops += 1
            await consume_once(member, consumer)
        except Exception as e:  # Redis blip: back off, keep going
            log.warning("consume_error", error=str(e))
            await asyncio.sleep(1.0)
