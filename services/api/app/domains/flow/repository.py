"""OWNER: M3. Tables flow_nodes and flow_edges."""

import json
from uuid import UUID

from civictrack_contracts.models import BeliefState, DataVersionRef
from ct_engine.cache import content_key
from ct_flow.graph import FlowEdge, FlowGraph, FlowNode
from ct_flow.optimise import CascadeWorld
from ct_reach.grid import to_metric
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.domains.flow.schemas import EdgeOut, NodeOut
from app.domains.reach.repository import NoData

_BELIEFS = " FROM belief_states b JOIN flow_edges e ON e.id::text = b.object_id WHERE b.object_kind = 'edge' AND e.district_id = :d"


async def fingerprint(db: AsyncConnection, district_id: str) -> str:
    parts = []
    for source in (
        " FROM flow_nodes b WHERE b.district_id = :d",
        " FROM flow_edges b WHERE b.district_id = :d",
        _BELIEFS,
    ):
        row = (
            await db.execute(text("SELECT count(*), max(b.updated_at)" + source), {"d": district_id})
        ).one()
        parts.append(f"{row[0]}:{row[1]}")
    return "|".join(parts)


async def load_graph(db: AsyncConnection, district_id: str) -> tuple[FlowGraph, dict[str, str]]:
    """(network, block of each edge)"""
    nodes = (
        await db.execute(
            text(
                "SELECT id, kind, storage_m3, initial_m3, catchment_m2, surface_m2, draw_m3_per_h, curve_number,"
                " exposed_households, ST_X(geom) lon, ST_Y(geom) lat FROM flow_nodes WHERE district_id = :d ORDER BY id"
            ),
            {"d": district_id},
        )
    ).all()
    if not nodes:
        raise NoData(f"no flow network for district {district_id}")
    edges = (
        await db.execute(text("SELECT * FROM flow_edges WHERE district_id = :d ORDER BY id"), {"d": district_id})
    ).all()
    graph_nodes = []
    for n in nodes:
        x, y = (0.0, 0.0) if n.lon is None else (float(v) for v in to_metric(n.lon, n.lat))
        graph_nodes.append(
            FlowNode(
                n.id, n.kind, n.storage_m3, n.initial_m3, n.catchment_m2, n.surface_m2, n.draw_m3_per_h,
                n.curve_number, n.exposed_households, x, y,
            )
        )  # fmt: skip
    graph = FlowGraph(
        graph_nodes,
        [
            FlowEdge(
                str(e.id), e.src, e.dst, e.capacity_q, e.recon_conf, e.repair_cost_inr, e.displaced_households,
                e.encroachment_m2,
            )
            for e in edges
        ],
    )  # fmt: skip
    return graph, {str(e.id): e.block_id for e in edges}


async def load_world(db: AsyncConnection, district_id: str) -> CascadeWorld:
    graph, blocks = await load_graph(db, district_id)
    rows = (
        await db.execute(
            text(
                "SELECT b.object_kind, b.object_id, b.p_good, b.ci_low, b.ci_high, b.n_effective_votes, b.updated_at"
                + _BELIEFS
                + " ORDER BY b.object_id"
            ),
            {"d": district_id},
        )
    ).mappings()
    beliefs = {r["object_id"]: BeliefState(**r) for r in rows}
    sha = content_key(
        graph=repr((graph.nodes, graph.edges, sorted(blocks.items()))),
        beliefs=repr([b.model_dump_json() for b in beliefs.values()]),
    )
    version = DataVersionRef(dataset=f"flow_world:{district_id}", version=sha[:12], sha256=sha)
    return CascadeWorld(graph, beliefs, blocks, [version])


async def list_nodes(db: AsyncConnection, district_id: str) -> list[NodeOut]:
    rows = await db.execute(
        text(
            "SELECT id, kind, ST_X(geom) lon, ST_Y(geom) lat, storage_m3 FROM flow_nodes"
            " WHERE district_id = :d ORDER BY id"
        ),
        {"d": district_id},
    )
    return [NodeOut(**r) for r in rows.mappings()]


async def list_edges(
    db: AsyncConnection, district_id: str | None = None, edge_id: UUID | None = None
) -> list[EdgeOut]:
    rows = await db.execute(
        text(
            "SELECT e.id, e.src, e.dst, e.capacity_q, e.recon_conf, 1 - b.p_good p_blocked, ST_AsGeoJSON(e.geom) geom"
            " FROM flow_edges e LEFT JOIN belief_states b ON b.object_kind = 'edge' AND b.object_id = e.id::text"
            " WHERE e.district_id = CAST(:d AS text) OR e.id = CAST(:i AS uuid) ORDER BY e.id"
        ),
        {"d": district_id, "i": edge_id},
    )
    return [EdgeOut(**{**r, "geom": json.loads(r["geom"]) if r["geom"] else None}) for r in rows.mappings()]
