"""OWNER: M2. audit.recorded (M1 posts the auditor's result) -> record + recompute certificates."""
from __future__ import annotations

from typing import Any

from civictrack_contracts.events import EventName

from app.core.db import session_scope
from app.core.events import on_event
from app.domains.verification.deps import default_publish, get_ledger, now_utc
from app.domains.verification.service import Ctx

from . import service


@on_event("m2", EventName.AUDIT_RECORDED)
async def on_audit_recorded(payload: dict[str, Any]) -> None:
    async with session_scope() as s:
        try:
            await service.record_result(Ctx(s, default_publish, now_utc()), get_ledger(), str(payload["audit_id"]), bool(payload["still_broken"]))
        except LookupError:
            pass            # unknown audit id: not ours (or already purged); never poison the stream
