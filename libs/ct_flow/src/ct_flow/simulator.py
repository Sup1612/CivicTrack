"""OWNER: M3. Deterministic tank-cascade water balance: S(t+1)=S(t)+inflow-evap-draw-spill; spill routed on edges capped by Q_max*(1-blockage).

In every step water moves from the highest node to the lowest. A full tank spills into its outgoing edges. What the
edges cannot carry floods the surroundings of that node and leaves the system. Spill from a node without outgoing
edges is normal outflow. This is a screening model: check a shortlist with a hydraulic model before building.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import numpy as np
from numpy.typing import NDArray

from ct_flow.graph import FlowGraph
from ct_flow.rainfall import runoff_mm

Floats = NDArray[np.float64]
EVAPORATION_MM_PER_H = 0.2  # about 5 mm a day   # [VERIFY]


@dataclass(frozen=True)
class Simulation:
    """Volumes in m3. The last axis is the batch: one column per simulated case."""

    node_ids: tuple[str, ...]
    final_storage: Floats
    initial_storage: Floats
    flooded: Floats
    runoff_in: Floats
    evaporated: Floats
    drawn: Floats
    outflow: Floats

    def balance_error(self) -> Floats:
        """Water in minus water accounted for. Must be zero apart from rounding."""
        kept = self.final_storage.sum(axis=0) - self.initial_storage.sum()
        out = self.evaporated + self.drawn + self.outflow + self.flooded.sum(axis=0)
        return np.asarray(self.runoff_in - kept - out)


def simulate(
    graph: FlowGraph, rainfall_mm: NDArray[Any], blocked: Mapping[str, bool | float], dt_h: float = 1.0
) -> Simulation:
    """One case. rainfall_mm: one value per step. blocked: edge id -> True/False or the blocked share (0-1)."""
    unknown = set(blocked) - set(graph.edge)
    if unknown:
        raise ValueError(f"unknown edges: {sorted(unknown)}")
    blockage = np.array([[float(blocked.get(e.edge_id, 0))] for e in graph.edges]).reshape(len(graph.edges), 1)
    return simulate_batch(graph, np.asarray(rainfall_mm, dtype=np.float64)[:, None], blockage, dt_h)


def simulate_batch(graph: FlowGraph, rainfall_mm: Floats, blockage: Floats, dt_h: float = 1.0) -> Simulation:
    """Many cases at once. rainfall_mm: (steps, 1 or cases). blockage: (edges, cases), in graph.edges order."""
    if dt_h <= 0 or rainfall_mm.ndim != 2 or (rainfall_mm < 0).any():
        raise ValueError("rainfall must be a (steps, cases) array >= 0 and dt_h > 0")
    if blockage.shape[0] != len(graph.edges) or not ((blockage >= 0) & (blockage <= 1)).all():
        raise ValueError("blockage needs one row per edge with values in [0, 1]")
    cases = blockage.shape[1]
    order = [graph.node[n] for n in graph.downstream_order]
    row = {n.node_id: i for i, n in enumerate(order)}
    edge_row = {e.edge_id: i for i, e in enumerate(graph.edges)}
    carry = np.array([e.capacity_q for e in graph.edges])[:, None] * 3600 * dt_h * (1 - blockage)
    runoff = {c: runoff_mm(rainfall_mm, c) / 1000 for c in {n.curve_number for n in order if n.catchment_m2 > 0}}
    ways_out = [[(edge_row[e.edge_id], row[e.dst]) for e in graph.out_edges(n.node_id)] for n in order]

    start = np.array([n.initial_m3 for n in order], dtype=np.float64)
    storage = np.repeat(start[:, None], cases, axis=1)
    flooded = np.zeros_like(storage)
    runoff_in, evaporated, drawn, outflow = (np.zeros(cases) for _ in range(4))
    for step in range(len(rainfall_mm)):
        arriving = np.zeros_like(storage)
        for i, n in enumerate(order):
            water = storage[i] + arriving[i]
            if n.catchment_m2 > 0:
                new = runoff[n.curve_number][step] * n.catchment_m2
                runoff_in += new
                water = water + new
            if n.surface_m2 > 0:
                lost = np.minimum(water, EVAPORATION_MM_PER_H * dt_h / 1000 * n.surface_m2)
                evaporated += lost
                water = water - lost
            if n.draw_m3_per_h > 0:
                used = np.minimum(water, n.draw_m3_per_h * dt_h)
                drawn += used
                water = water - used
            spill = np.maximum(water - n.storage_m3, 0)
            storage[i] = water - spill
            if not ways_out[i]:
                outflow += spill
                continue
            for e, target in ways_out[i]:
                moved = np.minimum(spill, carry[e])
                arriving[target] += moved
                spill = spill - moved
            flooded[i] += spill
    return Simulation(
        tuple(row), storage, start[:, None], flooded, runoff_in, evaporated, drawn, outflow
    )
