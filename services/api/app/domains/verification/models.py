"""OWNER: M2. Tables: belief_states, rater_reliability, solicitations, verification_decisions (additive), asset_hazards."""
from __future__ import annotations

from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class BeliefStateRow(Base):
    __tablename__ = "belief_states"
    object_kind: Mapped[str] = mapped_column(sa.String(16), primary_key=True)
    object_id: Mapped[str] = mapped_column(sa.String(64), primary_key=True)
    p_good: Mapped[float] = mapped_column(sa.Float)
    ci_low: Mapped[float] = mapped_column(sa.Float)
    ci_high: Mapped[float] = mapped_column(sa.Float)
    n_effective_votes: Mapped[float] = mapped_column(sa.Float)
    updated_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True))
    ledger_ref: Mapped[str | None] = mapped_column(sa.String(64), nullable=True)


class RaterReliabilityRow(Base):
    __tablename__ = "rater_reliability"
    rater_id: Mapped[str] = mapped_column(sa.String(36), primary_key=True)
    tpr: Mapped[float] = mapped_column(sa.Float)
    fpr: Mapped[float] = mapped_column(sa.Float)
    n_votes: Mapped[int] = mapped_column(sa.Integer)
    uninformative: Mapped[bool] = mapped_column(sa.Boolean, default=False)
    method: Mapped[str] = mapped_column(sa.String(32))
    updated_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True))


class SolicitationRow(Base):
    __tablename__ = "solicitations"
    id: Mapped[int] = mapped_column(sa.Integer, primary_key=True, autoincrement=True)
    ticket_id: Mapped[str] = mapped_column(sa.String(36), index=True)
    rater_id: Mapped[str | None] = mapped_column(sa.String(36), nullable=True)
    kind: Mapped[str] = mapped_column(sa.String(24))
    priority: Mapped[float] = mapped_column(sa.Float)
    status: Mapped[str] = mapped_column(sa.String(12), default="pending")      # pending | answered | expired
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True))


class VerificationDecisionRow(Base):
    """Last decision per ticket: makes consumers idempotent (publish only on change)."""
    __tablename__ = "verification_decisions"
    ticket_id: Mapped[str] = mapped_column(sa.String(36), primary_key=True)
    action: Mapped[str] = mapped_column(sa.String(16))
    p_good: Mapped[float] = mapped_column(sa.Float)
    n_effective_votes: Mapped[float] = mapped_column(sa.Float)
    decided_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True))


class AssetHazardRow(Base):
    __tablename__ = "asset_hazards"
    asset_id: Mapped[str] = mapped_column(sa.String(36), primary_key=True)
    model: Mapped[str] = mapped_column(sa.String(16))
    risk_30d: Mapped[float] = mapped_column(sa.Float)
    expected_downtime_days_if_fail: Mapped[float] = mapped_column(sa.Float)
    updated_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True))
