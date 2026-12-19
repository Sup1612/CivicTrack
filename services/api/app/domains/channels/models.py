"""OWNER: M1. evidence, idempotency_keys, channel_messages, volunteer_tasks.
`evidence` is range-partitioned by received_at on PostgreSQL; global client_event_id uniqueness is enforced by
`idempotency_keys` (a partitioned table cannot carry a UNIQUE that excludes the partition key)."""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Float, ForeignKey, Index, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, Bytes, JsonB, StrList, UtcDateTime, utcnow


class Evidence(Base):
    __tablename__ = "evidence"
    __table_args__ = (
        Index("ix_evidence_ticket_kind", "ticket_id", "kind"),
        Index("ix_evidence_asset_t", "asset_id", "t"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    client_event_id: Mapped[str] = mapped_column(String(120), index=True)
    kind: Mapped[str] = mapped_column(String(30))
    target_kind: Mapped[str] = mapped_column(String(8), default="asset")  # the submitted target: ticket|asset|edge|cell
    ticket_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)  # also set as linkage for reports
    asset_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    edge_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    cell_id: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    rater_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True, index=True)
    channel: Mapped[str] = mapped_column(String(24))
    lon: Mapped[float | None] = mapped_column(Float, nullable=True)
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    gps_accuracy_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    t: Mapped[datetime] = mapped_column(UtcDateTime)
    vote: Mapped[str | None] = mapped_column(String(10), nullable=True)
    value: Mapped[dict[str, Any]] = mapped_column(JsonB, default=dict)
    media_ids: Mapped[list[str]] = mapped_column(StrList, default=list)
    integrity_weight: Mapped[float] = mapped_column(Float)
    flags: Mapped[list[str]] = mapped_column(StrList, default=list)
    cluster_key: Mapped[str | None] = mapped_column(String(80), nullable=True)
    entered_by: Mapped[str | None] = mapped_column(String(80), nullable=True)
    hash: Mapped[str] = mapped_column(String(64))
    received_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow, index=True)


class IdempotencyKey(Base):
    __tablename__ = "idempotency_keys"
    key: Mapped[str] = mapped_column(String(120), primary_key=True)
    scope: Mapped[str] = mapped_column(String(30), default="evidence")
    ref_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)


class ChannelMessage(Base):
    __tablename__ = "channel_messages"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    channel: Mapped[str] = mapped_column(String(24))  # sms | ivr | push
    direction: Mapped[str] = mapped_column(String(8))  # in | out
    purpose: Mapped[str] = mapped_column(String(30), default="general")  # report|ack|help|solicitation|callback
    rater_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True, index=True)
    ticket_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True, index=True)
    body_enc: Mapped[bytes | None] = mapped_column(Bytes, nullable=True)  # AES-GCM; never stored in clear
    lang: Mapped[str | None] = mapped_column(String(5), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="queued")  # queued|scheduled|sent|delivered|failed
    vendor: Mapped[str] = mapped_column(String(24), default="sandbox")
    vendor_ref: Mapped[str | None] = mapped_column(String(80), nullable=True)
    send_after: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow, index=True)


class VolunteerTask(Base):
    __tablename__ = "volunteer_tasks"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    kind: Mapped[str] = mapped_column(String(24))
    target_kind: Mapped[str] = mapped_column(String(16))
    target_id: Mapped[str] = mapped_column(String(80))
    lon: Mapped[float | None] = mapped_column(Float, nullable=True)
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    value_score: Mapped[float] = mapped_column(Float, default=0.0)
    cost_est_inr: Mapped[int] = mapped_column(Integer, default=0)
    created_by_decision_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    audit_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True, unique=True)
    ticket_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    source_event_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="open")  # open|assigned|completed|cancelled
    assigned_to: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    due_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    result: Mapped[dict[str, Any]] = mapped_column(JsonB, default=dict)
    completed_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
