"""OWNER: M1. SLA clocks (pure). Hours from §5.5: triage 2, assignment 8, acceptance 4, repair by severity.

- `sla_deadline` (overall) = opened_at + triage + assignment + acceptance + repair(severity); fixed at open and
  NEVER moved later (reopen keeps it; pauses are tracked separately in paused_h).
- Only the **repair** stage can be paused, and only for coded external delays PARTS|BUDGET|ACCESS|POWER (a reason
  is mandatory and visible to the panchayat). TECHNICIAN is a delay cause but never pauses the clock.
- overdue <=> now > stage_deadline (+ paused hours if stage == repair)  or  now > sla_deadline + paused hours."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from civictrack_contracts import DelayCause

TRIAGE_H = 2.0
ASSIGNMENT_H = 8.0
ACCEPTANCE_H = 4.0
REPAIR_H_BY_SEVERITY = {5: 24.0, 4: 48.0, 3: 72.0, 2: 120.0, 1: 168.0}
PAUSING_CAUSES = frozenset({DelayCause.PARTS, DelayCause.BUDGET, DelayCause.ACCESS, DelayCause.POWER})
MAX_ESCALATION = 3  # L0 technician -> L1 block supervisor -> L2 district officer -> L3 district dashboard flag
ESCALATION_ROLE = {0: "technician", 1: "block_supervisor", 2: "district_officer", 3: "district_dashboard"}


class DelayCauseError(ValueError):
    pass


def repair_h(severity: int) -> float:
    return REPAIR_H_BY_SEVERITY.get(int(severity), 72.0)


def initial_deadline(opened_at: datetime, severity: int) -> datetime:
    return opened_at + timedelta(hours=TRIAGE_H + ASSIGNMENT_H + ACCEPTANCE_H + repair_h(severity))


def _h(delta: timedelta) -> float:
    return max(delta.total_seconds() / 3600.0, 0.0)


def current_pause_h(t: Any, now: datetime) -> float:
    if t.delay_started_at is None:
        return 0.0
    return _h(now - t.delay_started_at)


def total_paused_h(t: Any, now: datetime) -> float:
    return float(t.paused_h or 0.0) + current_pause_h(t, now)


def effective_deadline(t: Any, now: datetime) -> datetime:
    deadline: datetime = t.sla_deadline
    return deadline + timedelta(hours=total_paused_h(t, now))


def effective_stage_deadline(t: Any, now: datetime) -> datetime | None:
    stage_deadline: datetime | None = t.stage_deadline
    if stage_deadline is None:
        return None
    if t.stage == "repair":
        return stage_deadline + timedelta(hours=total_paused_h(t, now))
    return stage_deadline


def is_overdue(t: Any, now: datetime) -> bool:
    if t.stage == "none":
        return False
    sd = effective_stage_deadline(t, now)
    return (sd is not None and now > sd) or now > effective_deadline(t, now)


def set_delay_cause(t: Any, cause: DelayCause, reason: str | None, now: datetime) -> None:
    """Set/clear a delay cause. Switching cause closes the running pause first. Pause only in repair stage."""
    cause = DelayCause(cause)
    if cause != DelayCause.NONE and not (reason and reason.strip()):
        raise DelayCauseError("a delay cause requires a reason")
    end_pause(t, now)
    t.delay_cause = cause.value
    t.delay_reason = reason if cause != DelayCause.NONE else None
    if cause in PAUSING_CAUSES and t.stage == "repair":
        t.delay_started_at = now


def end_pause(t: Any, now: datetime) -> None:
    if t.delay_started_at is not None:
        h = current_pause_h(t, now)
        t.paused_h = float(t.paused_h or 0.0) + h
        mix = dict(t.delay_hours_by_cause or {})
        mix[t.delay_cause] = round(float(mix.get(t.delay_cause, 0.0)) + h, 4)
        t.delay_hours_by_cause = mix
        t.delay_started_at = None
