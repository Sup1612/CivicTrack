"""OWNER: M3. Response shapes that are not part of the shared contracts yet."""

from typing import Any, Literal

from pydantic import BaseModel


class FeatureCollection(BaseModel):
    """GeoJSON in EPSG:4326."""

    type: Literal["FeatureCollection"] = "FeatureCollection"
    features: list[dict[str, Any]]


class SampleAccepted(BaseModel):
    client_event_id: str
    status: Literal["stored", "duplicate"]
