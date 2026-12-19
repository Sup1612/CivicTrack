"""OWNER: M3. Rebuild a channel network from elevation, known tanks and roads.

Flow directions come from PySheds (fill pits, D8). From every tank the water is followed downhill to the next tank
or the edge of the map. Each road crossing on the way is assumed to be a culvert.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import Any

import numpy as np
from affine import Affine
from numpy.typing import NDArray
from pyproj import CRS
from pysheds.sgrid import sGrid  # type: ignore[import-untyped]
from pysheds.sview import Raster, ViewFinder  # type: ignore[import-untyped]
from shapely import LineString, STRtree  # type: ignore[import-untyped]

from ct_flow.graph import FlowEdge, FlowGraph, FlowNode

if not hasattr(np, "in1d"):  # PySheds 0.5 still calls this old name, which new NumPy versions have removed
    np.in1d = np.isin  # type: ignore[attr-defined]

Floats = NDArray[np.float64]
# Assumed channel cross-section until it is measured in the field.   # [VERIFY]
CHANNEL_WIDTH_M, CHANNEL_DEPTH_M, ROUGHNESS, MIN_SLOPE = 3.0, 1.0, 0.035, 0.0005
_STEP = {64: (-1, 0), 128: (-1, 1), 1: (0, 1), 2: (1, 1), 4: (1, 0), 8: (1, -1), 16: (0, -1), 32: (-1, -1)}


def manning_capacity(
    slope: float, width_m: float = CHANNEL_WIDTH_M, depth_m: float = CHANNEL_DEPTH_M, n: float = ROUGHNESS
) -> float:
    """Flow in m3/s of a full rectangular channel: Q = A * R^(2/3) * sqrt(slope) / n."""
    area = width_m * depth_m
    radius = area / (width_m + 2 * depth_m)
    return float(area * radius ** (2 / 3) * np.sqrt(max(slope, MIN_SLOPE)) / n)


@dataclass(frozen=True)
class Drainage:
    """Row 0 is the north edge, as in a raster file."""

    filled_m: Floats
    direction: NDArray[np.int64]
    upstream_cells: Floats
    transform: Affine

    def centre(self, row: int, col: int) -> tuple[float, float]:
        x, y = self.transform * (col + 0.5, row + 0.5)
        return float(x), float(y)

    def cell(self, x_m: float, y_m: float) -> tuple[int, int]:
        col, row = ~self.transform * (x_m, y_m)
        return int(np.floor(row)), int(np.floor(col))


def drainage(elevation_m: Floats, transform: Affine, epsg: int = 32643) -> Drainage:
    view = ViewFinder(affine=transform, shape=elevation_m.shape, nodata=np.float64(-9999), crs=CRS.from_epsg(epsg))
    dem = Raster(np.asarray(elevation_m, dtype=np.float64), viewfinder=view)
    grid = sGrid.from_raster(dem)
    filled = grid.resolve_flats(grid.fill_depressions(grid.fill_pits(dem)))
    direction = grid.flowdir(filled)
    return Drainage(
        np.asarray(filled, dtype=np.float64),
        np.asarray(direction, dtype=np.int64),
        np.asarray(grid.accumulation(direction), dtype=np.float64),
        transform,
    )


def reconstruct(land: Drainage, tanks: Sequence[FlowNode], roads: Sequence[LineString]) -> FlowGraph:
    """Connect tanks downhill. recon_conf falls with length and flatness, because flat D8 routes are unreliable."""
    tank_at = {land.cell(t.x_m, t.y_m): t.node_id for t in tanks}
    if len(tank_at) != len(tanks):
        raise ValueError("two tanks share one elevation cell")
    rows, cols = land.direction.shape
    if any(not (0 <= r < rows and 0 <= c < cols) for r, c in tank_at):
        raise ValueError("a tank lies outside the elevation data")
    pixel = abs(land.transform.a * land.transform.e)
    sized = [replace(t, catchment_m2=0.0) for t in tanks]
    nodes: dict[str, FlowNode] = {t.node_id: t for t in sized}
    edges: dict[str, FlowEdge] = {}
    index = STRtree(list(roads))

    for start, tank_id in tank_at.items():
        path, end = _follow(land, start, set(tank_at))
        if len(path) < 2:
            continue
        stops: list[tuple[int, str]] = [(0, tank_id)]
        for i, (a, b) in enumerate(zip(path, path[1:], strict=False)):
            step = LineString([land.centre(*a), land.centre(*b)])
            if len(roads) and index.query(step, predicate="intersects").size and i + 1 < len(path) - 1:
                if stops[-1][0] != i:  # a road running along the channel is one crossing, not many
                    stops.append((i + 1, _place(nodes, "culvert", land, b)))
                else:
                    stops[-1] = (i + 1, stops[-1][1]) if len(stops) > 1 else stops[-1]
        stops.append((len(path) - 1, tank_at[end] if end in tank_at else _place(nodes, "junction", land, end)))
        for (i, src), (k, dst) in zip(stops, stops[1:], strict=False):
            edge_id = f"{src}>{dst}"
            if edge_id in edges or src == dst or k <= i:
                continue
            length = sum(
                float(np.hypot(*np.subtract(land.centre(*p), land.centre(*q))))
                for p, q in zip(path[i:k], path[i + 1 : k + 1], strict=True)
            )
            slope = max(0.0, float(land.filled_m[path[i]] - land.filled_m[path[k]])) / length
            conf = float(np.clip(np.exp(-length / 10_000) * (0.5 + 0.5 * min(slope / 0.005, 1)), 0.05, 0.95))
            edges[edge_id] = FlowEdge(edge_id, src, dst, manning_capacity(slope), conf)

    _share_catchment(land, nodes, tank_at, pixel)
    return FlowGraph(list(nodes.values()), list(edges.values()))


def _follow(
    land: Drainage, start: tuple[int, int], tanks: set[tuple[int, int]]
) -> tuple[list[tuple[int, int]], tuple[int, int]]:
    path, here = [start], start
    while True:
        step = _STEP.get(int(land.direction[here]))
        if step is None:
            return path, here
        following = (here[0] + step[0], here[1] + step[1])
        inside = 0 <= following[0] < land.direction.shape[0] and 0 <= following[1] < land.direction.shape[1]
        if not inside or following in path[-2:]:
            return path, here
        path.append(following)
        here = following
        if here in tanks or len(path) > land.direction.size:
            return path, here


def _place(nodes: dict[str, FlowNode], kind: str, land: Drainage, cell: tuple[int, int]) -> str:
    """Create the node once. Paths that meet share it."""
    node_id = f"{kind}-{cell[0]}-{cell[1]}"
    if node_id not in nodes:
        x, y = land.centre(*cell)
        nodes[node_id] = FlowNode(node_id, kind, x_m=x, y_m=y)
    return node_id


def _share_catchment(
    land: Drainage, nodes: dict[str, FlowNode], tank_at: dict[tuple[int, int], str], pixel: float
) -> None:
    """Give each tank the land that reaches it first. Otherwise lower tanks would count upstream land twice."""
    own: dict[tuple[int, int], float] = {c: float(land.upstream_cells[c]) for c in tank_at}
    total = dict(own)
    for cell in tank_at:
        _, end = _follow(land, cell, set(tank_at))
        if end in own and end != cell:
            own[end] -= total[cell]
    for cell, tank_id in tank_at.items():
        nodes[tank_id] = replace(nodes[tank_id], catchment_m2=max(own[cell], 1.0) * pixel)


def stream_cells(land: Drainage, min_catchment_m2: float) -> NDArray[Any]:
    """Cells with enough land above them to form a stream."""
    return np.asarray(land.upstream_cells * abs(land.transform.a * land.transform.e) >= min_catchment_m2)
