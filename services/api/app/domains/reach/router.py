"""OWNER: M3. Domain: reach. Paths and shapes per docs/02_CONTRACTS.md."""

from typing import Annotated, Any, Literal
from uuid import UUID

from civictrack_contracts.models import ReachabilityItem, SignalSampleIn
from ct_reach.config import load
from fastapi import APIRouter, Depends, HTTPException, Query, Response

from app.core.stubs import stub_fixture
from app.domains.reach import platform, service
from app.domains.reach import repository as repo
from app.domains.reach.schemas import FeatureCollection, SampleAccepted

router = APIRouter(prefix="/reach", tags=["reach"])
Layer = Literal["gap-map", "towers", "candidates", "habitations"]


@router.get(
    "/reachability", response_model=list[ReachabilityItem], dependencies=[Depends(platform.staff_or_stub)]
)
async def reachability(district_id: str):
    """Blind spots first."""
    if not platform.m3_settings.live:
        return stub_fixture("reachability_list.json")
    async with platform.transaction() as db:
        return await repo.list_reachability(db, district_id, load("criticality")["reachability_threshold"])


@router.post("/signal-samples", status_code=201)
async def add_signal_sample(
    sample: SignalSampleIn, response: Response, user: Annotated[Any, Depends(platform.signed_in)]
) -> SampleAccepted:
    try:
        stored = await service.ingest_sample(sample, user)
    except PermissionError as e:
        raise HTTPException(403, str(e)) from e
    if not stored:
        response.status_code = 200
    return SampleAccepted(client_event_id=sample.client_event_id, status="stored" if stored else "duplicate")


@router.delete("/signal-samples", status_code=204, dependencies=[Depends(platform.signed_in)])
async def forget_signal_samples(consent_id: UUID) -> None:
    """Erase where and when samples were taken, after the consent was withdrawn with M1's route.

    Anyone signed in may call it: it only finishes an erasure that is already due, and it can be repeated.
    """
    try:
        await service.forget_samples(consent_id)
    except ValueError as e:
        raise HTTPException(409, str(e)) from e


@router.get("/signal-samples", dependencies=[Depends(platform.staff)])
async def list_signal_samples(
    bbox: str | None = Query(None, description="lon0,lat0,lon1,lat1"), limit: int = Query(5000, ge=1, le=20_000)
) -> FeatureCollection:
    """Where people reported signal (works = could reach the network). Feeds the blind-spot map."""
    box = None
    if bbox:
        try:
            x0, y0, x1, y1 = (float(v) for v in bbox.split(","))
        except ValueError as e:
            raise HTTPException(422, "bbox is lon0,lat0,lon1,lat1") from e
        box = (x0, y0, x1, y1)
    async with platform.transaction() as db:
        return FeatureCollection(features=await repo.sample_features(db, box, limit))


@router.get("/{layer}", dependencies=[Depends(platform.staff)])
async def map_layer(
    layer: Layer, district_id: str, limit: int = Query(5000, ge=1, le=20_000)
) -> FeatureCollection:
    """GeoJSON for lists and details. Use the vector tiles to draw whole districts.

    gap-map: evidence_status is never "no coverage"; without agreeing field samples it is "unverified_gap".
    """
    async with platform.transaction() as db:
        return FeatureCollection(features=await repo.features(db, layer, district_id, limit))
