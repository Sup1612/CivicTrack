"""OWNER: M3. Domain: reach. Paths and shapes per docs/02_CONTRACTS.md."""

from typing import Literal

from civictrack_contracts.models import ReachabilityItem, SignalSampleIn
from ct_reach.config import load
from fastapi import APIRouter, Depends, HTTPException, Query, Response

from app.core.stubs import stub_fixture
from app.domains.reach import platform, service
from app.domains.reach import repository as repo
from app.domains.reach.schemas import FeatureCollection, SampleAccepted

router = APIRouter(prefix="/reach", tags=["reach"])
Layer = Literal["gap-map", "towers", "candidates", "habitations"]


@router.get("/reachability", response_model=list[ReachabilityItem])
async def reachability(district_id: str):
    """Blind spots first."""
    if not platform.m3_settings.live:
        return stub_fixture("reachability_list.json")
    async with platform.transaction() as db:
        return await repo.list_reachability(db, district_id, load("criticality")["reachability_threshold"])


@router.post("/signal-samples", status_code=201, dependencies=[Depends(platform.require_live)])
async def add_signal_sample(sample: SignalSampleIn, response: Response) -> SampleAccepted:
    try:
        stored = await service.ingest_sample(sample)
    except PermissionError as e:
        raise HTTPException(403, str(e)) from e
    if not stored:
        response.status_code = 200
    return SampleAccepted(client_event_id=sample.client_event_id, status="stored" if stored else "duplicate")


@router.get("/{layer}", dependencies=[Depends(platform.require_live)])
async def map_layer(
    layer: Layer, district_id: str, limit: int = Query(5000, ge=1, le=20_000)
) -> FeatureCollection:
    """GeoJSON for lists and details. Use the vector tiles to draw whole districts.

    gap-map: evidence_status is never "no coverage"; without agreeing field samples it is "unverified_gap".
    """
    async with platform.transaction() as db:
        return FeatureCollection(features=await repo.features(db, layer, district_id, limit))
