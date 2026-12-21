"""OWNER: M1. Ticketing request/response envelopes (TicketOut itself comes from civictrack_contracts)."""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from civictrack_contracts import DelayCause, FaultCode, GeoPoint, TicketOut
from pydantic import BaseModel, ConfigDict, Field


class _M(BaseModel):
    model_config = ConfigDict(extra="forbid")


class TicketPage(_M):
    items: list[TicketOut]
    total: int
    limit: int
    offset: int


class TicketEventOut(_M):
    seq: int
    kind: str
    from_state: str | None
    to_state: str
    actor: str | None
    reason: str | None
    payload: dict[str, Any]
    at: datetime


class SlaOut(_M):
    ticket_id: uuid.UUID
    stage: str
    sla_deadline: datetime
    effective_deadline: datetime
    stage_deadline: datetime | None
    effective_stage_deadline: datetime | None
    paused_h: float
    pausing_now: bool
    delay_cause: DelayCause
    delay_reason: str | None
    overdue: bool
    escalation_level: int
    window_ends_at: datetime | None


class TriageIn(_M):
    fault_code: FaultCode
    severity: int | None = Field(default=None, ge=1, le=5)


class AssignIn(_M):
    technician_id: uuid.UUID
    reason: str | None = Field(default=None, max_length=500)


class ClaimIn(_M):
    client_event_id: str = Field(min_length=8, max_length=120)
    media_ids: list[uuid.UUID] = Field(default_factory=list)
    geom: GeoPoint | None = None
    gps_accuracy_m: float | None = Field(default=None, ge=0)
    t: datetime
    parts: list[str] = Field(default_factory=list, max_length=50)
    notes: str | None = Field(default=None, max_length=2000)


class ClaimOut(_M):
    ticket: TicketOut
    evidence_id: uuid.UUID
    window_ends_at: datetime
    flags: list[str]


class DelayIn(_M):
    cause: DelayCause
    reason: str | None = Field(default=None, max_length=1000)


class DispatchRunOut(_M):
    solved_at: datetime
    solver_version: str
    policy: str
    assigned: list[dict[str, Any]]
    unassigned: list[dict[str, Any]]
    total_cost: float
    baseline_greedy_cost: float | None


class KpiOut(_M):
    scope: str
    scope_id: str
    active: int
    overdue: int
    mttr_h: float | None
    downtime_pct: float
    verified_closure_rate: float | None
    n_verified: int
    n_unverified: int
    recurring_failure_assets: list[str]
    delay_cause_mix: dict[str, float]
    delay_cause_source: str
    n_assets: int
    refreshed_at: datetime
    source: str
