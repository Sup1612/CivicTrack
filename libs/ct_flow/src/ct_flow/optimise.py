"""OWNER: M3. Turn a water network and its blockage beliefs into a cascade decision for ct_engine (spec 6.C 4-5).

Two objectives, chosen with DecisionRequest.objective_variant:
- people_and_facilities (default): less flood exposure, in household-m3 (flood water x households near the node)
- water_security: more water kept in the tanks at the end of the simulated period, in m3
They can disagree, see pareto().
"""

from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import numpy as np
from civictrack_contracts.enums import BeliefObjectKind, TaskKind
from civictrack_contracts.interfaces import BeliefSampler
from civictrack_contracts.models import BeliefState, Candidate, DataVersionRef, DecisionRequest, GeoPoint
from ct_engine.cascade_plugin import CascadeObjective
from ct_engine.decision_card import DecisionInputs
from ct_engine.optimiser import Constraints
from ct_engine.scenarios import belief_draws
from ct_engine.voi import VoiTarget
from numpy.typing import NDArray
from pyproj import Transformer

from ct_flow.blockage import possibly_blocked
from ct_flow.bundles import RepairUnit, as_candidates, downstream_bundles, repair_units
from ct_flow.graph import FlowGraph
from ct_flow.rainfall import storm_scenarios
from ct_flow.simulator import Simulation, simulate_batch

Floats = NDArray[np.float64]
FLOOD, WATER = "people_and_facilities", "water_security"
_BATCH = 8000
_THREADS = 4


def flood_exposure(graph: FlowGraph, result: Simulation) -> Floats:
    """Flood water at each node times the households near it, per case."""
    households = np.array([graph.node[n].exposed_households for n in result.node_ids], dtype=np.float64)
    return np.asarray(households @ result.flooded)


def stored_water(graph: FlowGraph, result: Simulation) -> Floats:
    return np.asarray(result.final_storage.sum(axis=0))


class RepairEvaluator:
    """Simulates repair combinations in all scenarios. Both objectives come out of the same runs."""

    def __init__(self, graph: FlowGraph, units: Sequence[RepairUnit], rainfall_mm: Floats, blocked: NDArray[np.bool_]):
        """rainfall_mm: (steps, scenarios). blocked: (edges, scenarios) in graph.edges order, before any repair."""
        row = {e.edge_id: i for i, e in enumerate(graph.edges)}
        self.graph, self.rainfall, self.blocked = graph, rainfall_mm, blocked
        self._clears = np.zeros((len(units), len(graph.edges)), dtype=bool)
        for i, unit in enumerate(units):
            self._clears[i, [row[e] for e in unit.edge_ids]] = True
        # Repairing a unit that is not blocked in a scenario changes nothing, so that case is not simulated again.
        self._matters = self._clears.astype(np.int64) @ blocked > 0  # (units, scenarios)
        self._known: dict[tuple[int, int], tuple[float, float]] = {}

    def benefits(self, combinations: NDArray[np.bool_]) -> tuple[Floats, Floats]:
        """(flood exposure avoided, water gained), each (combinations, scenarios), compared with no repair."""
        n_units, n_scenarios = self._matters.shape
        bit = 1 << np.arange(n_units, dtype=np.int64)
        effective = np.einsum("cu,uz,u->cz", combinations.astype(np.int64), self._matters.astype(np.int64), bit)
        columns = range(n_scenarios)
        wanted = {(int(k), z) for z in columns for k in np.unique(effective[:, z])} | {(0, z) for z in columns}
        self._simulate(sorted(wanted - set(self._known)))
        out = np.array([[self._known[int(k), z] for z, k in enumerate(line)] for line in effective])
        base = np.array([self._known[0, z] for z in columns])
        return base[:, 0] - out[..., 0], out[..., 1] - base[:, 1]

    def _simulate(self, cases: list[tuple[int, int]]) -> None:
        def run(part: list[tuple[int, int]]) -> list[tuple[float, float]]:
            keys, z = np.array(part, dtype=np.int64).T
            repaired = (keys[:, None] >> np.arange(len(self._clears)) & 1) @ self._clears.astype(np.int64) > 0
            still_blocked = self.blocked[:, z] & ~repaired.T
            result = simulate_batch(self.graph, self.rainfall[:, z], still_blocked.astype(np.float64))
            return list(
                zip(flood_exposure(self.graph, result).tolist(), stored_water(self.graph, result).tolist(), strict=True)
            )

        parts = [cases[i : i + _BATCH] for i in range(0, len(cases), _BATCH)]
        with ThreadPoolExecutor(_THREADS) as pool:
            for part, values in zip(parts, pool.map(run, parts), strict=True):
                self._known.update(zip(part, values, strict=True))


@dataclass(frozen=True)
class CascadeWorld:
    """Everything needed for repair decisions in one cascade."""

    graph: FlowGraph
    beliefs: Mapping[str, BeliefState]
    """Edge id -> M2 belief (object_kind edge). Edges without a belief count as clear."""
    block_of_edge: Mapping[str, str]
    data_versions: Sequence[DataVersionRef]
    storm_mean_mm: float = 120.0  # [VERIFY] with IMD data for the pilot
    photo_cost_inr: int = 100  # [VERIFY] with the volunteers
    units: list[RepairUnit] = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "units", repair_units(self.graph, possibly_blocked(self.beliefs)))


def prepare(
    request: DecisionRequest, world: CascadeWorld, sampler: BeliefSampler
) -> tuple[list[Candidate], DecisionInputs]:
    """Build the scenarios for ct_engine: one random storm and one draw of every blockage belief per scenario."""
    if request.objective_variant not in (FLOOD, WATER):
        raise ValueError(f"unknown objective_variant {request.objective_variant!r}")
    graph, units, n = world.graph, world.units, request.n_scenarios
    candidates = as_candidates(graph, units, dict(world.block_of_edge))
    evaluator = RepairEvaluator(graph, units, *_scenarios(request, world, sampler))
    which = 0 if request.objective_variant == FLOOD else 1
    objective = CascadeObjective(
        [c.candidate_id for c in candidates],
        lambda combinations: evaluator.benefits(combinations)[which],
        n,
        downstream_bundles(graph, units),
        request.risk_rho,
    )
    centrality = graph.edge_centrality()
    return candidates, DecisionInputs(
        objective=objective,
        exact_problem=None,
        data_versions=world.data_versions,
        beliefs={u.unit_id: [world.beliefs[e] for e in u.edge_ids] for u in units},
        baseline_scores={
            "largest_first": _score(units, lambda e: graph.edge[e].encroachment_m2),
            "centrality": _score(units, lambda e: centrality[e]),
            "catchment_rank": _score(units, graph.catchment_above_m2),
        },
        voi_targets={u.unit_id: _photo_target(world, u) for u in units},
        verification_cost_inr={TaskKind.CULVERT_PHOTO: world.photo_cost_inr},
    )


def pareto(
    request: DecisionRequest, world: CascadeWorld, sampler: BeliefSampler
) -> list[tuple[tuple[str, ...], float, float]]:
    """Plans that cannot be improved in one objective without losing in the other, within the request's limits.

    Each entry: (repaired units, flood exposure avoided, water gained). Only for networks small enough to try all.
    """
    candidates = as_candidates(world.graph, world.units, dict(world.block_of_edge))
    n = len(candidates)
    if n > 14:
        raise ValueError("too many repair units to try every combination")
    ids = [c.candidate_id for c in candidates]
    cost: dict[str, float] = {c.candidate_id: c.cost_inr for c in candidates}
    limits = Constraints(
        request.budget_inr, request.max_items, {c.candidate_id: c.harm for c in candidates}, request.harm_cap
    )
    plans = [
        plan
        for k in range(1 << n)
        if _fits(plan := tuple(j for i, j in enumerate(ids) if k >> i & 1), cost, limits)
    ]
    combinations = np.array([[j in plan for j in ids] for plan in plans], dtype=bool).reshape(len(plans), n)
    evaluator = RepairEvaluator(world.graph, world.units, *_scenarios(request, world, sampler))
    flood, water = (values.mean(axis=1) for values in evaluator.benefits(combinations))
    front: list[tuple[tuple[str, ...], float, float]] = []
    for i in sorted(range(len(plans)), key=lambda i: (-flood[i], -water[i], len(plans[i]))):
        if not front or water[i] > front[-1][2] + 1e-9:
            front.append((plans[i], float(flood[i]), float(water[i])))
    return front


def _fits(plan: tuple[str, ...], cost: Mapping[str, float], limits: Constraints) -> bool:
    return all(limits.allows(plan[:i], j, cost) for i, j in enumerate(plan))


def _scenarios(
    request: DecisionRequest, world: CascadeWorld, sampler: BeliefSampler
) -> tuple[Floats, NDArray[np.bool_]]:
    n, edges = request.n_scenarios, world.graph.edges
    rain = storm_scenarios(request.seed, n, mean_mm=world.storm_mean_mm)
    known = sorted(e for e in world.beliefs if e in world.graph.edge)
    blocked = np.zeros((len(edges), n), dtype=bool)
    if known:
        clear = belief_draws(sampler, [world.beliefs[e] for e in known], n, request.seed)
        row = {e.edge_id: i for i, e in enumerate(edges)}
        blocked[[row[e] for e in known]] = ~clear.T
    return rain, blocked


def _score(units: Sequence[RepairUnit], of_edge: Callable[[str], float]) -> dict[str, float]:
    return {u.unit_id: max(of_edge(e) for e in u.edge_ids) for u in units}


def _photo_target(world: CascadeWorld, unit: RepairUnit) -> VoiTarget:
    """Photograph the segment we know least about."""
    edge = min(unit.edge_ids, key=lambda e: (abs(world.beliefs[e].p_good - 0.5), e))
    ends = [world.graph.node[n] for n in (world.graph.edge[edge].src, world.graph.edge[edge].dst)]
    lon, lat = Transformer.from_crs(32643, 4326, always_xy=True).transform(
        sum(n.x_m for n in ends) / 2, sum(n.y_m for n in ends) / 2
    )
    place = GeoPoint(lon=lon, lat=lat) if any(n.x_m or n.y_m for n in ends) else None
    return VoiTarget(TaskKind.CULVERT_PHOTO, BeliefObjectKind.EDGE, edge, place)
