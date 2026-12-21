"""OWNER: M1. AUTHORITATIVE ticket state machine (§5.5). Pure: mutates any object with the Ticket attributes
(the ORM row in production, a dataclass in the Hypothesis tests) so the property tests exercise this exact code.

    (none)        --open-->            REPORTED
    REPORTED      --triage-->          TRIAGED        guard: fault, severity, priority assigned
    TRIAGED       --assign-->          ASSIGNED       guard: technician has capacity
    ASSIGNED      --accept-->          IN_REPAIR      guard: accepting technician is the assignee
    ASSIGNED      --reassign-->        ASSIGNED       non-state event (ticket.reassigned)
    IN_REPAIR     --claim-->           CLAIMED_FIXED  guard: >=1 photo + geotag
    CLAIMED_FIXED --start_verify-->    VERIFYING      automatic, same transaction; window = verification_window_h
    VERIFYING     --verify_close-->    VERIFIED_CLOSED
    VERIFYING     --verify_reopen-->   REOPENED       escalation_level += 1, SLA clock NOT reset
    VERIFYING     --window_expire-->   UNVERIFIED_CLOSED  guard: now >= window_ends_at
    REOPENED      --reopen_assign-->   ASSIGNED       automatic, escalated assignee
Anything else raises IllegalTransition. UNVERIFIED_CLOSED and VERIFIED_CLOSED are terminal."""
from __future__ import annotations

from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

from civictrack_contracts import TicketState as S

from app.domains.ticketing import sla


class Ev(StrEnum):
    OPEN = "open"
    TRIAGE = "triage"
    ASSIGN = "assign"
    REASSIGN = "reassign"
    ACCEPT = "accept"
    CLAIM = "claim"
    START_VERIFY = "start_verify"
    VERIFY_CLOSE = "verify_close"
    VERIFY_REOPEN = "verify_reopen"
    WINDOW_EXPIRE = "window_expire"
    REOPEN_ASSIGN = "reopen_assign"


TRANSITIONS: dict[tuple[S | None, Ev], S] = {
    (None, Ev.OPEN): S.REPORTED,
    (S.REPORTED, Ev.TRIAGE): S.TRIAGED,
    (S.TRIAGED, Ev.ASSIGN): S.ASSIGNED,
    (S.ASSIGNED, Ev.ACCEPT): S.IN_REPAIR,
    (S.ASSIGNED, Ev.REASSIGN): S.ASSIGNED,
    (S.IN_REPAIR, Ev.CLAIM): S.CLAIMED_FIXED,
    (S.CLAIMED_FIXED, Ev.START_VERIFY): S.VERIFYING,
    (S.VERIFYING, Ev.VERIFY_CLOSE): S.VERIFIED_CLOSED,
    (S.VERIFYING, Ev.VERIFY_REOPEN): S.REOPENED,
    (S.VERIFYING, Ev.WINDOW_EXPIRE): S.UNVERIFIED_CLOSED,
    (S.REOPENED, Ev.REOPEN_ASSIGN): S.ASSIGNED,
}
TERMINAL = frozenset({S.VERIFIED_CLOSED, S.UNVERIFIED_CLOSED})
OPEN_STATES = frozenset(s for s in S if s not in TERMINAL)
# pauses are only possible while the repair clock runs
PAUSABLE_STATES = frozenset({S.ASSIGNED, S.IN_REPAIR})


class IllegalTransition(Exception):
    def __init__(self, state: Any, ev: Ev, why: str = "") -> None:
        super().__init__(f"illegal transition {state} --{ev}-->" + (f" ({why})" if why else ""))
        self.state, self.ev, self.why = state, ev, why


class GuardFailed(IllegalTransition):
    pass


def next_state(state: S | str | None, ev: Ev) -> S:
    key = (S(state) if state is not None else None, ev)
    if key not in TRANSITIONS:
        raise IllegalTransition(state, ev)
    return TRANSITIONS[key]


def apply(t: Any, ev: Ev, now: datetime, *, technician_id: Any = None, has_capacity: bool = True,
          has_photo: bool = False, has_geotag: bool = False, window_h: float = 72.0) -> tuple[S | None, S]:
    """Apply one event to ticket-like `t`. Returns (from_state, to_state). Raises IllegalTransition/GuardFailed."""
    frm = S(t.state) if t.state is not None else None
    to = next_state(frm, ev)

    if ev == Ev.OPEN:
        t.opened_at = now
        t.sla_deadline = sla.initial_deadline(now, t.severity)
        t.stage, t.stage_deadline = "triage", now + timedelta(hours=sla.TRIAGE_H)
        t.escalation_level = 0
    elif ev == Ev.TRIAGE:
        if not t.fault_code or not t.severity or t.priority is None:
            raise GuardFailed(frm, ev, "fault, severity and priority must be assigned")
        t.triaged_at = now
        t.stage, t.stage_deadline = "assignment", now + timedelta(hours=sla.ASSIGNMENT_H)
    elif ev in (Ev.ASSIGN, Ev.REOPEN_ASSIGN, Ev.REASSIGN):
        if technician_id is None:
            raise GuardFailed(frm, ev, "technician required")
        if not has_capacity:
            raise GuardFailed(frm, ev, "technician has no capacity")
        if ev == Ev.REASSIGN and technician_id == t.assigned_technician_id:
            raise GuardFailed(frm, ev, "already assigned to this technician")
        t.assigned_technician_id = technician_id
        t.assigned_at = now
        if ev != Ev.REASSIGN:
            t.stage, t.stage_deadline = "acceptance", now + timedelta(hours=sla.ACCEPTANCE_H)
    elif ev == Ev.ACCEPT:
        if technician_id is not None and technician_id != t.assigned_technician_id:
            raise GuardFailed(frm, ev, "only the assigned technician can accept")
        t.accepted_at = now
        t.stage, t.stage_deadline = "repair", now + timedelta(hours=sla.repair_h(t.severity))
        if t.delay_cause in {c.value for c in sla.PAUSING_CAUSES} and t.delay_started_at is None:
            t.delay_started_at = now  # cause coded before acceptance starts pausing once repair runs
    elif ev == Ev.CLAIM:
        if not (has_photo and has_geotag):
            raise GuardFailed(frm, ev, "proof needs at least one photo and a geotag")
        t.claimed_at = now
        t.claimed_by_technician_id = t.assigned_technician_id
        sla.end_pause(t, now)
    elif ev == Ev.START_VERIFY:
        t.window_ends_at = now + timedelta(hours=window_h)
        t.stage, t.stage_deadline = "none", None
    elif ev == Ev.VERIFY_CLOSE:
        t.closed_at = now
    elif ev == Ev.VERIFY_REOPEN:
        t.escalation_level = min(int(t.escalation_level) + 1, sla.MAX_ESCALATION)
        t.window_ends_at = None
        t.closed_at = None
        # sla_deadline untouched on purpose: reopen never buys more time
    elif ev == Ev.WINDOW_EXPIRE:
        if t.window_ends_at is None or now < t.window_ends_at:
            raise GuardFailed(frm, ev, "verification window still open")
        t.closed_at = now

    t.state = to.value
    if to in TERMINAL:
        t.stage, t.stage_deadline = "none", None
        t.overdue = False
    return frm, to
