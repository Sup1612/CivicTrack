"""OWNER: M1. Channel jobs (Celery task names "channels.<name>")."""
from __future__ import annotations

from typing import Any

BEAT_SCHEDULE: dict[str, dict[str, Any]] = {}


async def process_media_job(media_id: str) -> dict[str, Any]:
    """EXIF strip + face blur + thumbnail; original deleted (see channels/media.py)."""
    import uuid

    from app.domains.channels.media import process_media

    return await process_media(uuid.UUID(media_id))
