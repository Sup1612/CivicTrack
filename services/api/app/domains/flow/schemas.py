"""OWNER: M3. FLOW answers. These shapes are not part of the shared contracts yet."""

from typing import Annotated, Any
from uuid import UUID

from pydantic import BaseModel, Field


class NodeOut(BaseModel):
    id: str
    kind: str
    lon: float | None
    lat: float | None
    storage_m3: float


class EdgeOut(BaseModel):
    id: UUID
    src: str
    dst: str
    capacity_q: float
    recon_conf: float
    p_blocked: float | None = Field(description="1 - p_good from M2's belief; null = nobody has checked")
    geom: dict[str, Any] | None = None


class GraphOut(BaseModel):
    nodes: list[NodeOut]
    edges: list[EdgeOut]


class SimulateIn(BaseModel):
    district_id: str
    rainfall_mm: list[Annotated[float, Field(ge=0, le=500)]] = Field(min_length=1, max_length=240)
    """One value per hour."""
    blocked: dict[str, Annotated[float, Field(ge=0, le=1)]] = Field(default_factory=dict)
    """Edge id -> blocked share. Other edges count as clear."""


class SimulateOut(BaseModel):
    flooded_m3: dict[str, float]
    final_storage_m3: dict[str, float]
    flood_exposure_household_m3: float
    outflow_m3: float
    balance_error_m3: float
    note: str = "Screening model. Field-check before any work."
