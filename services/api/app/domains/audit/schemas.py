"""OWNER: M2."""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class AuditResultIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    still_broken: bool
    audited_at: datetime | None = None


class AuditOut(BaseModel):
    audit_id: str
    ticket_id: str
    stratum: str
    audit_kind: str
    population: str
    sampled_at: datetime
    audited_at: datetime | None
    still_broken: bool | None
