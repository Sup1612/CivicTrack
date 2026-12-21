"""OWNER: M2. Request/response shapes that are not in contracts (contract models are reused wherever they exist)."""
from __future__ import annotations

from datetime import datetime

from civictrack_contracts.models import BeliefState
from pydantic import BaseModel, ConfigDict, Field


class _S(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BeliefRef(_S):
    object_kind: str
    object_id: str


class BeliefBatchIn(_S):
    items: list[BeliefRef] = Field(max_length=500)


class BeliefBatchOut(_S):
    items: list[BeliefState]


class PosteriorPoint(_S):
    t: datetime
    n_votes: int
    p_good: float
    n_effective_votes: float
    action: str


class SolicitationOut(_S):
    rater_id: str | None
    kind: str
    priority: float
    status: str


class VerificationStatus(_S):
    ticket_id: str
    latest_action: str | None
    latest_p_good: float | None
    n_effective_votes: float | None
    history: list[PosteriorPoint]
    solicitations: list[SolicitationOut]
