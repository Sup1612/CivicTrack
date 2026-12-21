"""OWNER: M1. Shared async Redis client (tests swap in fakeredis via set_redis)."""
from __future__ import annotations

from typing import Any

import redis.asyncio as aioredis

from app.core.config import settings

_client: Any = None


def get_redis() -> Any:
    global _client
    if _client is None:
        _client = aioredis.from_url(settings.redis_url)
    return _client


def set_redis(client: Any) -> None:
    global _client
    _client = client
