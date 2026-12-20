"""OWNER: M2."""
from __future__ import annotations

from pydantic import BaseModel


class TechnicianScoreOut(BaseModel):
    technician_id: str
    block_id: str
    n: int
    observed_rate: float
    expected_rate: float
    score: float


class DelayMixOut(BaseModel):
    panchayat_id: str
    mix: dict[str, float]


class BlockScoreOut(BaseModel):
    block_id: str
    n_technicians: int
    n_tickets: int
    mean_score: float | None


class RiskAssetOut(BaseModel):
    asset_id: str
    model: str
    risk_30d: float
    expected_downtime_days_if_fail: float
