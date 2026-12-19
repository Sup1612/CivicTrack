"""OWNER: M3. Domain: flow. Paths per docs/02_CONTRACTS.md."""

import asyncio
from uuid import UUID

import numpy as np
from ct_flow.optimise import flood_exposure
from ct_flow.simulator import simulate
from fastapi import APIRouter, Depends, HTTPException

from app.domains.flow import repository as repo
from app.domains.flow.schemas import EdgeOut, GraphOut, SimulateIn, SimulateOut
from app.domains.reach import platform
from app.domains.reach.repository import NoData

router = APIRouter(prefix="/flow", tags=["flow"], dependencies=[Depends(platform.require_live)])


@router.get("/graph")
async def graph(district_id: str) -> GraphOut:
    async with platform.transaction() as db:
        return GraphOut(
            nodes=await repo.list_nodes(db, district_id), edges=await repo.list_edges(db, district_id)
        )


@router.post("/simulate")
async def run_simulation(body: SimulateIn) -> SimulateOut:
    """What happens in this storm if these channels are blocked? Nothing is stored."""
    try:
        async with platform.transaction() as db:
            network, _ = await repo.load_graph(db, body.district_id)
        result = await asyncio.to_thread(simulate, network, np.array(body.rainfall_mm), body.blocked)
    except NoData as e:
        raise HTTPException(404, str(e)) from e
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    by_node = zip(result.node_ids, result.flooded[:, 0], result.final_storage[:, 0], strict=True)
    flooded, stored = {}, {}
    for node_id, f, s in by_node:
        flooded[node_id], stored[node_id] = float(f), float(s)
    return SimulateOut(
        flooded_m3=flooded,
        final_storage_m3=stored,
        flood_exposure_household_m3=float(flood_exposure(network, result)[0]),
        outflow_m3=float(result.outflow[0]),
        balance_error_m3=float(result.balance_error()[0]),
    )


@router.get("/edges/{edge_id}")
async def edge(edge_id: UUID) -> EdgeOut:
    async with platform.transaction() as db:
        found = await repo.list_edges(db, edge_id=edge_id)
    if not found:
        raise HTTPException(404, "unknown edge")
    return found[0]
