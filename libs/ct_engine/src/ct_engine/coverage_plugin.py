"""OWNER: M3. Coverage benefit for tower siting (spec 6.A "fast marginal gain", 6.B item 7).

For cell g, scenario z and chosen set S, the chance of signal is a noisy-OR over existing and chosen towers:
    C_g(S) = 1 - (1 - existing_g) * prod_{j in S} (1 - p_gj)
    F_z(S) = sum_g w_gz * (C_gz(S) - C_gz(empty set))
so adding j gains sum_g w_g * (1 - C_g(S)) * p_gj. Only the product w_g * (1 - C_g(S)) is ever needed. It is kept
as one array, the "unmet demand", and adding j multiplies it by (1 - p_gj) in the cells j reaches.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import cached_property
from typing import Any

import numpy as np
from numpy.typing import DTypeLike, NDArray

from ct_engine.scenarios import risk_adjusted

Floats = NDArray[np.floating[Any]]
MIN_SIGNAL_PROB = 0.05
"""Weaker cell-candidate links are treated as zero, which keeps the matrix sparse."""


@dataclass(frozen=True)
class CoverageProblem:
    """Sparse cells x candidates links. Candidate j owns rows link_start[j]:link_start[j + 1]."""

    candidate_ids: tuple[str, ...]
    link_start: NDArray[np.int64]
    link_cell: NDArray[np.int64]
    link_prob: Floats
    """Signal probability, shape (n_links, n_scenarios)."""
    unmet_demand: Floats
    """Demand weight x chance of no signal from existing towers, shape (n_cells, n_scenarios)."""

    @property
    def n_scenarios(self) -> int:
        return int(self.unmet_demand.shape[1])

    @cached_property
    def merged_cells(self) -> tuple[NDArray[np.bool_], NDArray[np.float64]]:
        """For yes/no problems: cells covered by exactly the same candidates, merged into groups.

        Returns (group x candidate coverage, value of each group). Cells nobody covers are left out.
        """
        n_cells, n_candidates = self.unmet_demand.shape[0], len(self.candidate_ids)
        covered = np.zeros((n_cells, n_candidates), dtype=bool)
        covered[self.link_cell, np.repeat(np.arange(n_candidates), np.diff(self.link_start))] = True
        value = self.unmet_demand[:, 0].astype(np.float64)
        useful = covered.any(axis=1) & (value > 0)
        packed, group = np.unique(np.packbits(covered[useful], axis=1), axis=0, return_inverse=True)
        rows = np.unpackbits(packed, axis=1, count=n_candidates).astype(bool)
        return rows, np.bincount(group.ravel(), weights=value[useful], minlength=len(rows))

    def scenario(self, z: int) -> "CoverageProblem":
        """The same problem in scenario z alone. Shares memory with the original."""
        if not 0 <= z < self.n_scenarios:
            raise IndexError(f"scenario {z} out of range")
        return CoverageProblem(
            self.candidate_ids,
            self.link_start,
            self.link_cell,
            self.link_prob[:, z : z + 1],
            self.unmet_demand[:, z : z + 1],
        )


def build_coverage_problem(
    signal_prob: Mapping[str, tuple[NDArray[np.integer[Any]], Floats]],
    demand_weight: Floats,
    existing_prob: Floats,
    dtype: DTypeLike = np.float64,
) -> CoverageProblem:
    """Validate inputs and drop weak links.

    signal_prob:   candidate id -> (cell indices, probabilities of shape (n_links, n_scenarios))
    demand_weight: w_g, shape (n_cells, n_scenarios)
    existing_prob: chance of signal from existing towers, same shape
    dtype:         float32 halves memory for district-size problems
    """
    if demand_weight.ndim != 2 or demand_weight.shape != existing_prob.shape:
        raise ValueError("demand_weight and existing_prob must both have shape (n_cells, n_scenarios)")
    if not (np.isfinite(demand_weight).all() and (demand_weight >= 0).all()):
        raise ValueError("demand_weight must be finite and >= 0")
    _check_probability("existing_prob", existing_prob)
    n_cells, n_scenarios = demand_weight.shape

    starts, cells_kept, prob_kept = [0], [], []
    for candidate_id, (cells, prob) in signal_prob.items():
        if prob.shape != (cells.size, n_scenarios):
            raise ValueError(f"{candidate_id}: probabilities must have shape ({cells.size}, {n_scenarios})")
        _check_probability(candidate_id, prob)
        if cells.size and (cells.min() < 0 or cells.max() >= n_cells):
            raise ValueError(f"{candidate_id}: cell index out of range")
        if np.unique(cells).size != cells.size:
            raise ValueError(f"{candidate_id}: the same cell is listed twice")
        strong = np.where(prob >= MIN_SIGNAL_PROB, prob, 0.0).astype(dtype)
        keep = strong.any(axis=1)
        cells_kept.append(cells[keep].astype(np.int64))
        prob_kept.append(strong[keep])
        starts.append(starts[-1] + int(keep.sum()))

    return CoverageProblem(
        candidate_ids=tuple(signal_prob),
        link_start=np.array(starts, dtype=np.int64),
        link_cell=np.concatenate(cells_kept) if cells_kept else np.empty(0, dtype=np.int64),
        link_prob=np.concatenate(prob_kept) if prob_kept else np.empty((0, n_scenarios), dtype=dtype),
        unmet_demand=(demand_weight * (1 - existing_prob)).astype(dtype),
    )


def threshold_problem(problem: CoverageProblem, min_prob: float = 0.5) -> CoverageProblem:
    """Yes/no version for the exact solver: a candidate fully serves a cell when its average probability there is
    at least `min_prob`. A cell is worth its average unmet demand, so existing towers still count."""
    covered = problem.link_prob.mean(axis=1) >= min_prob
    links_before = np.concatenate([[0], np.cumsum(covered)])
    return CoverageProblem(
        candidate_ids=problem.candidate_ids,
        link_start=links_before[problem.link_start].astype(np.int64),
        link_cell=problem.link_cell[covered],
        link_prob=np.ones((int(covered.sum()), 1)),
        unmet_demand=problem.unmet_demand.mean(axis=1, keepdims=True, dtype=np.float64),
    )


def _check_probability(name: str, prob: Floats) -> None:
    if not ((prob >= 0) & (prob <= 1)).all():  # also rejects NaN
        raise ValueError(f"{name}: probabilities must be in [0, 1]")


class CoverageObjective:
    """Supplies `gain(S, j)` for ct_engine.optimiser.

    It remembers the last S it was asked about. Growing S is cheap, and asking about an unrelated S only rebuilds
    the cells that were touched. Because of this memory, do not share one instance between threads.

    With rho > 0 the risk-adjusted objective is no longer guaranteed to be submodular, so greedy becomes a
    heuristic there.
    """

    def __init__(self, problem: CoverageProblem, rho: float = 0.0) -> None:
        self.problem = problem
        self.rho = rho
        self._index = {c: i for i, c in enumerate(problem.candidate_ids)}
        self._unmet = problem.unmet_demand.copy()
        self._current: frozenset[str] = frozenset()
        self._benefit = np.zeros(problem.n_scenarios)
        self._solo: NDArray[np.float64] | None = None

    @property
    def candidate_ids(self) -> tuple[str, ...]:
        return self.problem.candidate_ids

    @property
    def n_scenarios(self) -> int:
        return self.problem.n_scenarios

    @property
    def submodular(self) -> bool:
        return self.rho == 0

    def for_scenario(self, z: int) -> "CoverageObjective":
        return CoverageObjective(self.problem.scenario(z))

    def solo_gains(self) -> NDArray[np.float64]:
        """Calculated once and kept: they do not depend on the budget, so reruns reuse them."""
        if self._solo is None:
            empty: frozenset[str] = frozenset()
            rows = [self.scenario_gain(empty, j) for j in self.candidate_ids]
            self._solo = np.array(rows, dtype=np.float64).reshape(len(rows), self.n_scenarios)
        return self._solo

    def averaged(self) -> "CoverageObjective":
        p = self.problem
        means = (a.mean(axis=1, keepdims=True, dtype=np.float64) for a in (p.link_prob, p.unmet_demand))
        return CoverageObjective(CoverageProblem(p.candidate_ids, p.link_start, p.link_cell, *means))

    def scenario_gain(self, selected: frozenset[str], candidate: str) -> NDArray[np.float64]:
        """Extra benefit in every scenario when `candidate` joins `selected`."""
        self._move_to(selected)
        if candidate in selected:
            return np.zeros(self.n_scenarios)
        return self._unmet_served_by(candidate)

    def gain(self, selected: frozenset[str], candidate: str) -> float:
        """Increase of the (risk-adjusted) objective when `candidate` joins `selected`."""
        extra = self.scenario_gain(selected, candidate)
        if self.rho == 0:
            return float(extra.mean())
        return risk_adjusted(self._benefit + extra, self.rho) - risk_adjusted(self._benefit, self.rho)

    def benefit_by_scenario(self, selected: Sequence[str]) -> NDArray[np.float64]:
        """F_z(S) for every scenario z."""
        self._move_to(frozenset(selected))
        return self._benefit.copy()

    def _links(self, candidate: str) -> tuple[NDArray[np.int64], Floats]:
        i = self._index[candidate]
        rows = slice(int(self.problem.link_start[i]), int(self.problem.link_start[i + 1]))
        return self.problem.link_cell[rows], self.problem.link_prob[rows]

    def _unmet_served_by(self, candidate: str) -> NDArray[np.float64]:
        cells, prob = self._links(candidate)
        return np.asarray((self._unmet[cells] * prob).sum(axis=0, dtype=np.float64))

    def _move_to(self, selected: frozenset[str]) -> None:
        if selected == self._current:
            return
        if not self._current <= selected:
            for j in self._current:
                cells, _ = self._links(j)
                self._unmet[cells] = self.problem.unmet_demand[cells]
            self._current = frozenset()
            self._benefit = np.zeros(self.problem.n_scenarios)
        # Fixed order, so rounding does not depend on Python's set ordering.
        for j in sorted(selected - self._current, key=self._index.__getitem__):
            self._benefit = self._benefit + self._unmet_served_by(j)
            cells, prob = self._links(j)
            self._unmet[cells] *= 1 - prob
        self._current = selected
