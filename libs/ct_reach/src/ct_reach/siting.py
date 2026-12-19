"""OWNER: M3. Turn maps into a tower decision: scenarios of signal, demand and beliefs for ct_engine (spec 6.B 7-8).

Each scenario asks "what if our model is wrong in this way?": a shared error in the signal model, a separate error
per tower, different fall-off with distance, different antenna heights, misplaced or non-existent listed towers,
and different demand. Cells with field evidence are then set to what M2's BeliefSampler draws for them.
"""

from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from civictrack_contracts.enums import BeliefObjectKind, CandidateKind, TaskKind
from civictrack_contracts.interfaces import BeliefSampler
from civictrack_contracts.models import BeliefState, Candidate, DataVersionRef, DecisionRequest, GeoPoint
from ct_engine.coverage_plugin import (
    MIN_SIGNAL_PROB,
    CoverageObjective,
    CoverageProblem,
    build_coverage_problem,
    threshold_problem,
)
from ct_engine.decision_card import DecisionInputs
from ct_engine.equity import demand_weight
from ct_engine.scenarios import belief_draws, demand_multipliers, generator
from ct_engine.voi import VoiTarget
from numpy.typing import NDArray

from ct_reach.config import load
from ct_reach.grid import to_lonlat
from ct_reach.propagation import signal_probability
from ct_reach.signal_model import Site, SiteSignal, Terrain, predict

Floats = NDArray[np.float64]
MIN_SPACING_M = 1000.0
PEOPLE_AND_FACILITIES, VILLAGE_COUNT = "people_and_facilities", "village_count"


@dataclass(frozen=True)
class Demand:
    """Per cell, in grid order."""

    population: Floats
    deprivation: Floats
    criticality: Floats
    village_cells: NDArray[np.int64]
    """Cell of each habitation, used by the village_count objective."""


@dataclass(frozen=True)
class CandidateSite:
    site: Site
    cost_inr: int
    block_id: str
    label: str

    def as_candidate(self) -> Candidate:
        lon, lat = to_lonlat(self.site.x_m, self.site.y_m)
        return Candidate(
            candidate_id=self.site.site_id,
            kind=CandidateKind.TOWER_SITE,
            cost_inr=self.cost_inr,
            group_id=self.block_id,
            label=self.label,
            payload={"lon": float(lon), "lat": float(lat), "height_m": self.site.height_m},
        )


@dataclass(frozen=True)
class SitingWorld:
    """Everything needed for tower siting in one district."""

    terrain: Terrain
    demand: Demand
    existing: Sequence[Site]
    candidates: Sequence[CandidateSite]
    data_versions: Sequence[DataVersionRef]
    beliefs: Mapping[int, BeliefState] = field(default_factory=dict)
    """Cell index -> M2 belief (object_kind cell)."""
    signal_check_cost_inr: int = 200  # [VERIFY] with the volunteers


class SignalScenarios:
    """Random errors shared by all towers, plus a per-tower part that depends only on the tower's id."""

    def __init__(self, seed: int, n: int) -> None:
        self.seed, self.n = seed, n
        config = load("propagation")
        self._threshold = float(config["signal_threshold_dbm"])
        self._sigma = float(config["shadow_sigma_db"])
        self._spread = config["scenarios"]
        rng = generator(seed, "signal_model")
        self._bias = rng.normal(0, self._spread["model_bias_db"], n)
        self._slope = rng.normal(0, self._spread["distance_slope_error"], n)

    def probability(self, signal: SiteSignal) -> NDArray[np.float32]:
        """P(signal) with shape (cells of this site, scenarios)."""
        site, s = signal.site, self._spread
        rng = generator(self.seed, f"site|{site.site_id}")
        own_error = rng.normal(0, s["site_error_db"], self.n)
        height = np.maximum(1 + rng.normal(0, s["height_error"], self.n), 0.3)
        shift = rng.normal(0, 1, (2, self.n))
        exists = rng.random(self.n) < site.conf

        per_decade = 44.9 - 6.55 * np.log10(site.height_m)
        log_d = np.log10(np.maximum(signal.distance_m, 20) / 1000)[:, None]
        moved = log_d
        if site.conf < s["low_confidence"]:
            length = np.maximum(np.hypot(*shift), 1e-9)
            shift = shift / length * np.minimum(length / 2, 1) * s["position_error_m"]
            away = np.hypot(signal.dx_m[:, None] - shift[0], signal.dy_m[:, None] - shift[1])
            moved = np.log10(np.maximum(away, 20) / 1000)
        rsrp = (
            signal.rsrp_dbm[:, None]
            + self._bias
            + own_error
            + 13.82 * np.log10(height)
            - per_decade * (moved * (1 + self._slope) - log_d)
        )
        p = signal_probability(rsrp, self._threshold, self._sigma)
        return np.asarray(p * exists, dtype=np.float32)


def prepare(
    request: DecisionRequest, world: SitingWorld, sampler: BeliefSampler | None = None
) -> tuple[list[Candidate], DecisionInputs]:
    """Build the scenarios for ct_engine. The budget plays no role, so the result can be cached for reruns."""
    if request.objective_variant not in (PEOPLE_AND_FACILITIES, VILLAGE_COUNT):
        raise ValueError(f"unknown objective_variant {request.objective_variant!r}")
    if world.beliefs and sampler is None:
        raise ValueError("cells have beliefs, so a BeliefSampler is needed")
    n, n_cells = request.n_scenarios, world.terrain.grid.n_cells
    scenarios = SignalScenarios(request.seed, n)

    no_signal = np.ones((n_cells, n), dtype=np.float32)
    for site in world.existing:
        signal = predict(world.terrain, site)
        no_signal[signal.cells] *= 1 - scenarios.probability(signal)
    if world.beliefs and sampler is not None:
        cells = sorted(world.beliefs)
        drawn = belief_draws(sampler, [world.beliefs[c] for c in cells], n, request.seed)
        no_signal[cells] = ~drawn.T

    def reach_of(c: CandidateSite) -> tuple[NDArray[Any], NDArray[Any]]:
        signal = predict(world.terrain, c.site)
        p = scenarios.probability(signal)
        useful = p.max(axis=1, initial=0) >= MIN_SIGNAL_PROB  # dropping the rest early saves gigabytes
        return signal.cells[useful], p[useful]

    with ThreadPoolExecutor(4) as pool:
        links = dict(zip((c.site.site_id for c in world.candidates), pool.map(reach_of, world.candidates), strict=True))

    d = world.demand
    weight = demand_weight(d.population, d.deprivation, d.criticality, request.equity_lambda)
    sigma = float(load("propagation")["scenarios"]["demand_sigma"])
    people = weight[:, None].astype(np.float32) * demand_multipliers(request.seed, n_cells, n, sigma).astype(np.float32)
    existing = 1 - no_signal
    by_people = build_coverage_problem(links, people, existing, np.float32)
    by_village = _village_problem(links, existing, d.village_cells, n_cells)
    main = by_people if request.objective_variant == PEOPLE_AND_FACILITIES else by_village

    positions = {c.site.site_id: (c.site.x_m, c.site.y_m) for c in world.candidates}
    return [c.as_candidate() for c in world.candidates], DecisionInputs(
        objective=CoverageObjective(main, request.risk_rho),
        exact_problem=threshold_problem(main),
        data_versions=world.data_versions,
        beliefs={j: [world.beliefs[g] for g in cells if g in world.beliefs] for j, (cells, _) in links.items()},
        baseline_objectives={"village_count": CoverageObjective(by_village)},
        positions_m=positions,
        min_spacing_m=MIN_SPACING_M,
        voi_targets=_where_to_measure(world, links, main.unmet_demand.mean(axis=1, dtype=np.float64), by_people is main),
        verification_cost_inr={TaskKind.SIGNAL_CHECK: world.signal_check_cost_inr},
    )


def _village_problem(
    links: Mapping[str, tuple[NDArray[Any], NDArray[Any]]],
    existing: NDArray[Any],
    village_cells: NDArray[np.int64],
    n_cells: int,
) -> CoverageProblem:
    """One unit per habitation, no matter how many people live there."""
    reduced = {}
    for j, (cells, p) in links.items():
        row_of = np.full(n_cells, -1)
        row_of[cells] = np.arange(len(cells))
        rows = row_of[village_cells]
        reached = np.flatnonzero(rows >= 0)
        reduced[j] = (reached, p[rows[reached]])
    ones = np.ones((len(village_cells), existing.shape[1]), dtype=np.float32)
    return build_coverage_problem(reduced, ones, existing[village_cells], np.float32)


def _where_to_measure(
    world: SitingWorld, links: Mapping[str, tuple[NDArray[Any], NDArray[Any]]], unmet: NDArray[Any], per_cell: bool
) -> dict[str, VoiTarget]:
    """For each candidate, the cell where a signal check says most: uncertain signal where much demand is unmet."""
    if not per_cell:
        unmet = (world.demand.population + world.demand.criticality).astype(np.float64)
    x, y = world.terrain.grid.centres()
    targets = {}
    for j, (cells, p) in links.items():
        if cells.size == 0:
            continue
        mean = p.mean(axis=1)
        cell = int(cells[np.argmax(unmet[cells] * mean * (1 - mean))])
        lon, lat = to_lonlat(x[cell], y[cell])
        targets[j] = VoiTarget(
            TaskKind.SIGNAL_CHECK,
            BeliefObjectKind.CELL,
            world.terrain.grid.cell_id(cell),
            GeoPoint(lon=float(lon), lat=float(lat)),
        )
    return targets
