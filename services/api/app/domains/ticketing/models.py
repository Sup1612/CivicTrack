"""OWNER: M1. tickets, ticket_events, assignments."""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, JsonB, UtcDateTime, utcnow


class Ticket(Base):
    __tablename__ = "tickets"
    __table_args__ = (Index("ix_tickets_state_panchayat", "state", "panchayat_id"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    asset_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("assets.id"), index=True)
    district_id: Mapped[str] = mapped_column(String(64), index=True)
    block_id: Mapped[str] = mapped_column(String(64), index=True)
    panchayat_id: Mapped[str] = mapped_column(String(64), index=True)
    state: Mapped[str] = mapped_column(String(24), index=True)
    fault_code: Mapped[str] = mapped_column(String(24))
    severity: Mapped[int] = mapped_column(Integer)
    priority: Mapped[float] = mapped_column(Float, default=0.0)
    opened_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    # Overall SLA deadline fixed at open. NEVER moves later (not on reopen, not on pause: pauses add paused_h).
    sla_deadline: Mapped[datetime] = mapped_column(UtcDateTime)
    stage: Mapped[str] = mapped_column(String(16), default="triage")  # triage|assignment|acceptance|repair|none
    stage_deadline: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    escalation_level: Mapped[int] = mapped_column(Integer, default=0)
    overdue: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    delay_cause: Mapped[str] = mapped_column(String(16), default="none")
    delay_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    delay_started_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    paused_h: Mapped[float] = mapped_column(Float, default=0.0)
    delay_hours_by_cause: Mapped[dict[str, Any]] = mapped_column(JsonB, default=dict)
    assigned_technician_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("technicians.id"), nullable=True, index=True
    )
    claimed_by_technician_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    reporter_rater_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True, index=True)
    triaged_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    assigned_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    accepted_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    claimed_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    window_ends_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    closure_ledger_seq: Mapped[int | None] = mapped_column(Integer, nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1)

    __mapper_args__ = {"version_id_col": version}


class TicketEvent(Base):
    """One row per transition (from_state != to_state) plus non-state events (reassign, escalate, delay)."""

    __tablename__ = "ticket_events"
    __table_args__ = (UniqueConstraint("ticket_id", "event_key", name="uq_ticket_events_key"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    ticket_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tickets.id"), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    event_key: Mapped[str] = mapped_column(String(120))
    kind: Mapped[str] = mapped_column(String(32))
    from_state: Mapped[str | None] = mapped_column(String(24), nullable=True)
    to_state: Mapped[str] = mapped_column(String(24))
    actor: Mapped[str | None] = mapped_column(String(80), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JsonB, default=dict)
    at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow, index=True)


class Assignment(Base):
    __tablename__ = "assignments"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    ticket_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tickets.id"), index=True)
    technician_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("technicians.id"), index=True)
    cost: Mapped[float] = mapped_column(Float)
    solved_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    solver_version: Mapped[str] = mapped_column(String(40))
    policy: Mapped[str] = mapped_column(String(40), default="min_cost")
    explanation: Mapped[str | None] = mapped_column(Text, nullable=True)
