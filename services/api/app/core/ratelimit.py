"""OWNER: M1. Sliding-window rate limits in Redis (sorted set per key, atomic MULTI pipeline).
Limits never reject evidence: exceeding marks it `rate_limited` with integrity_weight 0.1 (see channels/integrity)."""
from __future__ import annotations

import time
import uuid

from app.core.redis import get_redis


async def hit(key: str, limit: int, window_s: int, now: float | None = None) -> bool:
    """Record one hit; return True if this hit is WITHIN the limit (i.e. allowed)."""
    now = now if now is not None else time.time()
    k = f"ct:rl:{key}"
    member = f"{now:.6f}:{uuid.uuid4().hex[:8]}"
    async with get_redis().pipeline(transaction=True) as p:
        p.zremrangebyscore(k, 0, now - window_s)
        p.zadd(k, {member: now})
        p.zcard(k)
        p.expire(k, window_s + 60)
        res = await p.execute()
    return int(res[2]) <= limit
