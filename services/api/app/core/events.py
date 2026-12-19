"""OWNER: M1. Redis Streams event bus. Producers call publish(); consumers register handlers by (member, event name).
Validation: payload must contain the required keys from EVENT_CONTRACT."""
import json
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

import redis.asyncio as aioredis
from civictrack_contracts import EVENT_CONTRACT, EventName

from app.core.config import settings

STREAM = "ct.events"
Handler = Callable[[dict[str, Any]], Awaitable[None]]
_HANDLERS: dict[tuple[str, EventName], list[Handler]] = {}


def on_event(member: str, name: EventName):
    """Decorator used in domains/<d>/consumer.py. member in {'m1','m2','m3'}."""
    def deco(fn: Handler) -> Handler:
        _HANDLERS.setdefault((member, name), []).append(fn)
        return fn
    return deco


async def publish(name: EventName, payload: dict[str, Any], trace_id: str | None = None) -> str:
    _, _, required = EVENT_CONTRACT[name]
    missing = [k for k in required if k not in payload]
    if missing:
        raise ValueError(f"{name}: missing payload keys {missing}")
    r = aioredis.from_url(settings.redis_url)
    try:
        return (await r.xadd(STREAM, {
            "name": name.value, "payload": json.dumps(payload, default=str), "event_id": str(uuid.uuid4()),
            "occurred_at": datetime.now(UTC).isoformat(), "trace_id": trace_id or "",
        })).decode()
    finally:
        await r.aclose()


def handlers_for(member: str) -> dict[EventName, list[Handler]]:
    return {n: h for (m, n), h in _HANDLERS.items() if m == member}
