"""Network reconstruction from elevation, and satellite evidence."""

from datetime import UTC, datetime
from uuid import UUID

import numpy as np
import pytest
from affine import Affine
from ct_flow.blockage import satellite_evidence
from ct_flow.crossings import drainage, manning_capacity, reconstruct, stream_cells
from ct_flow.graph import FlowNode
from shapely import LineString

pytestmark = pytest.mark.m3
X0, Y0, SIZE = 700_000, 1_463_000, 30


def valley():
    """100 x 60 cells. A V-shaped valley runs from north to south with a fall of 0.2 m per cell."""
    row, col = np.mgrid[0:100, 0:60]
    elevation = 800 - 0.2 * row + 0.5 * np.abs(col - 30)
    return drainage(elevation.astype(float), Affine(SIZE, 0, X0, 0, -SIZE, Y0))


def at(land, name, row, col=30):
    x, y = land.centre(row, col)
    return FlowNode(name, "tank", 1000, x_m=x, y_m=y)


def test_tanks_are_connected_downhill_through_the_road():
    land = valley()
    road = LineString([(X0, Y0 - 45 * SIZE), (X0 + 60 * SIZE, Y0 - 45 * SIZE)])
    graph = reconstruct(land, [at(land, "low", 80), at(land, "high", 20)], [road])
    (culvert,) = [n for n in graph.nodes if n.kind == "culvert"]
    links = {(e.src, e.dst): e for e in graph.edges}
    assert ("high", culvert.node_id) in links and (culvert.node_id, "low") in links
    assert abs(Y0 - culvert.y_m - 45 * SIZE) <= SIZE
    assert all(0.05 <= e.recon_conf <= 0.95 and e.capacity_q > 0 for e in graph.edges)
    high, low = graph.node["high"].catchment_m2, graph.node["low"].catchment_m2
    both = land.upstream_cells[land.cell(graph.node["low"].x_m, graph.node["low"].y_m)] * SIZE**2
    assert high > 0 and high + low == pytest.approx(both)  # upstream land is counted once
    assert stream_cells(land, 50 * SIZE**2)[50, 30] and not stream_cells(land, 50 * SIZE**2)[50, 5]


def test_no_roads_and_bad_tanks():
    land = valley()
    graph = reconstruct(land, [at(land, "high", 20), at(land, "low", 80)], [])
    assert ("high", "low") in {(e.src, e.dst) for e in graph.edges}
    with pytest.raises(ValueError, match="share"):
        reconstruct(land, [at(land, "a", 20), at(land, "b", 20)], [])
    with pytest.raises(ValueError, match="outside"):
        reconstruct(land, [FlowNode("a", "tank", 1, x_m=0, y_m=0)], [])


def test_manning_known_value():
    # 3 x 1 m, slope 0.001, n 0.035: A = 3, R = 0.6 -> 3 * 0.711 * 0.0316 / 0.035 = 1.93 m3/s
    assert manning_capacity(0.001) == pytest.approx(1.93, abs=0.01)
    assert manning_capacity(-1) == manning_capacity(0) > 0


def test_satellite_evidence_only_on_a_clear_change():
    edge, t = UUID(int=7), datetime(2026, 12, 1, tzinfo=UTC)
    before = np.full(20, 0.2)
    found = satellite_evidence(edge, before, before + 0.35, t)
    assert found.kind == "satellite_change" and found.edge_id == edge and found.vote is None
    assert found.value == {"median_index_change": 0.35, "n_pixels": 20}
    assert satellite_evidence(edge, before, before + 0.05, t) is None
    cloudy = np.where(np.arange(20) < 17, np.nan, 0.9)
    assert satellite_evidence(edge, before, cloudy, t) is None
