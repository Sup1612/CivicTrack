"""OWNER: M1. Platform tables: ledger_entries, data_versions, evidence_packs, outbox, processed_events."""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, ForeignKey, Integer, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, Bytes, JsonB, UtcDateTime, utcnow


class LedgerEntryRow(Base):
    """Append-only (DB trigger rejects UPDATE/DELETE on PostgreSQL). Spec in core/ledger.py."""

    __tablename__ = "ledger_entries"
    seq: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    kind: Mapped[str] = mapped_column(String(40), index=True)
    ref_id: Mapped[str] = mapped_column(String(120), index=True)
    payload_bytes: Mapped[bytes] = mapped_column(Bytes)
    payload_hash: Mapped[str] = mapped_column(String(64))
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)


class DataVersion(Base):
    __tablename__ = "data_versions"
    __table_args__ = (UniqueConstraint("dataset", "version", name="uq_data_versions"),)
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    dataset: Mapped[str] = mapped_column(String(120))
    version: Mapped[str] = mapped_column(String(80))
    licence: Mapped[str | None] = mapped_column(String(120), nullable=True)
    source_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    sha256: Mapped[str] = mapped_column(String(64))
    fetched_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    ledger_seq: Mapped[int | None] = mapped_column(Integer, nullable=True)


class EvidencePack(Base):
    __tablename__ = "evidence_packs"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    ref_id: Mapped[str] = mapped_column(String(120), index=True)
    ledger_from_seq: Mapped[int] = mapped_column(Integer)
    ledger_to_seq: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    created_by: Mapped[str | None] = mapped_column(String(80), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)


class Outbox(Base):
    """Transactional outbox: events are written with the state change, a relay pushes them to Redis."""

    __tablename__ = "outbox"
    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True,
                                    autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(36), unique=True)
    name: Mapped[str] = mapped_column(String(60))
    payload: Mapped[dict[str, Any]] = mapped_column(JsonB)
    aggregate_id: Mapped[str | None] = mapped_column(String(80), nullable=True, index=True)
    trace_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    published_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True, index=True)
    stream_id: Mapped[str | None] = mapped_column(String(40), nullable=True)


class ProcessedEvent(Base):
    """Consumer-side dedupe: (consumer group, event_id) handled once."""

    __tablename__ = "processed_events"
    member: Mapped[str] = mapped_column(String(8), primary_key=True)
    event_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(60))
    processed_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)


class StaffAccessLog(Base):
    __tablename__ = "staff_access_log"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    role: Mapped[str] = mapped_column(String(40))
    method: Mapped[str] = mapped_column(String(8))
    path: Mapped[str] = mapped_column(String(300))
    status: Mapped[int] = mapped_column(Integer)
    at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow, index=True)
