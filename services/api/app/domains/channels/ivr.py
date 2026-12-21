"""OWNER: M1. IVR flow (vendor-neutral). Cost control: citizens give a MISSED CALL, the system calls back.

    missed_call(from)            -> rater found/created, callback session created (status=callback_queued)
    answered(session)            -> if the caller has a ticket in VERIFYING (original reporter / solicited) the
                                    session is bound to it and the ticket menu plays; else ask for the asset code
    code(session, digits)        -> keypad digits of the 6-char short code (+ '#'); unique match -> menu
    dtmf(session, digit)         -> 1 = report fault, 2 = it works, 3 = still broken, 9 = repeat
Callbacks requested by `solicitation.ranked` create the session bound to the ticket directly.
Session state lives in Redis (`ct:ivr:<sid>`, 30 min TTL)."""
from __future__ import annotations

import json
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any

from app.core.redis import get_redis

TTL_S = 1800


@dataclass
class IvrSession:
    sid: str
    rater_id: str
    lang: str = "kn"
    stage: str = "callback_queued"  # callback_queued | enter_code | menu | done
    asset_id: str | None = None
    ticket_id: str | None = None
    short_code: str | None = None
    purpose: str = "missed_call"  # missed_call | solicitation
    attempts: int = 0
    history: list[str] = field(default_factory=list)


async def save(sess: IvrSession) -> None:
    await get_redis().set(f"ct:ivr:{sess.sid}", json.dumps(asdict(sess)), ex=TTL_S)


async def load(sid: str) -> IvrSession | None:
    raw = await get_redis().get(f"ct:ivr:{sid}")
    if not raw:
        return None
    return IvrSession(**json.loads(raw))


def new_sid() -> str:
    return f"ivr-{uuid.uuid4().hex[:16]}"


@dataclass
class IvrReply:
    sid: str
    stage: str
    prompt_key: str
    text: str
    hangup: bool = False
    data: dict[str, Any] = field(default_factory=dict)
