"""OWNER: M2. Tables: audits, audit_certificates, audit_sample_runs (additive: seed + ledger proof of every sampling run)."""
from __future__ import annotations

from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class AuditRow(Base):
    __tablename__ = "audits"
    audit_id: Mapped[str] = mapped_column(sa.String(36), primary_key=True)
    ticket_id: Mapped[str] = mapped_column(sa.String(48), index=True, unique=True)
    stratum: Mapped[str] = mapped_column(sa.String(64))
    audit_kind: Mapped[str] = mapped_column(sa.String(10))
    population: Mapped[str] = mapped_column(sa.String(24))          # class of the closure (verified/unverified)
    sampled_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True))
    audited_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), nullable=True)
    auditor_id: Mapped[str | None] = mapped_column(sa.String(36), nullable=True)
    still_broken: Mapped[bool | None] = mapped_column(sa.Boolean, nullable=True)
    sample_run_id: Mapped[str | None] = mapped_column(sa.String(36), nullable=True)


class AuditCertificateRow(Base):
    __tablename__ = "audit_certificates"
    id: Mapped[int] = mapped_column(sa.Integer, primary_key=True, autoincrement=True)
    scope: Mapped[str] = mapped_column(sa.String(80), index=True)
    population: Mapped[str] = mapped_column(sa.String(24))
    n_audits: Mapped[int] = mapped_column(sa.Integer)
    n_false_closures: Mapped[int] = mapped_column(sa.Integer)
    upper_bound: Mapped[float] = mapped_column(sa.Float)
    confidence: Mapped[float] = mapped_column(sa.Float)
    method: Mapped[str] = mapped_column(sa.String(24))
    computed_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True))
    ledger_ref: Mapped[str | None] = mapped_column(sa.String(64), nullable=True)


class AuditSampleRunRow(Base):
    __tablename__ = "audit_sample_runs"
    run_id: Mapped[str] = mapped_column(sa.String(36), primary_key=True)
    seed: Mapped[int] = mapped_column(sa.BigInteger)
    fraction: Mapped[float] = mapped_column(sa.Float)
    as_of: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True))
    n_pool: Mapped[int] = mapped_column(sa.Integer)
    n_selected: Mapped[int] = mapped_column(sa.Integer)
    ledger_ref: Mapped[str] = mapped_column(sa.String(64))
