"""OWNER: M2. Table: technician_scores."""
from __future__ import annotations

from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class TechnicianScoreRow(Base):
    __tablename__ = "technician_scores"
    technician_id: Mapped[str] = mapped_column(sa.String(36), primary_key=True)
    block_id: Mapped[str] = mapped_column(sa.String(64), index=True)
    n: Mapped[int] = mapped_column(sa.Integer)
    observed_rate: Mapped[float] = mapped_column(sa.Float)
    expected_rate: Mapped[float] = mapped_column(sa.Float)
    score: Mapped[float] = mapped_column(sa.Float)
    consent_publish: Mapped[bool] = mapped_column(sa.Boolean, default=False)
    updated_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True))
