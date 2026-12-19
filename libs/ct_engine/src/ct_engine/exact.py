"""OWNER: M3. Exact solver (OR-Tools CP-SAT) used to measure how far greedy is from the best possible answer.

It solves the yes/no coverage problem: a cell is served if at least one chosen candidate covers it. Greedy must be
scored on that same problem before comparing, otherwise the gap mixes two different objectives.
"""

from collections.abc import Mapping
from dataclasses import dataclass

import numpy as np
from ortools.sat.python import cp_model

from ct_engine.coverage_plugin import CoverageObjective, CoverageProblem
from ct_engine.optimiser import Constraints, _check_inputs

_VALUE_TOTAL = 10**9  # CP-SAT needs integers: cell values are scaled so they add up to about this
_HARM_SCALE = 10**6


@dataclass(frozen=True)
class ExactResult:
    items: tuple[str, ...]
    value: float
    upper_bound: float
    """No selection can be worth more than this. Equals `value` when proven_optimal."""
    proven_optimal: bool


def solve_exact(
    problem: CoverageProblem,
    cost: Mapping[str, float],
    constraints: Constraints,
    effort_limit: float = 20.0,
) -> ExactResult:
    """Best selection for a yes/no problem (see coverage_plugin.threshold_problem).

    effort_limit is CP-SAT's "deterministic time", roughly seconds. Unlike a clock it stops at the same point on
    every computer, so results stay reproducible. If it runs out, proven_optimal is False.
    """
    ids = problem.candidate_ids
    _check_inputs(ids, cost, constraints)
    if problem.n_scenarios != 1 or not (problem.link_prob == 1).all():
        raise ValueError("the exact solver needs a yes/no problem; use threshold_problem first")
    if any(cost[j] != int(cost[j]) for j in ids):
        raise ValueError("costs must be whole rupees")

    model = cp_model.CpModel()
    chosen = [model.new_bool_var(j) for j in ids]
    _add_limits(model, chosen, ids, cost, constraints)

    covered_by, values = _merge_cells(problem)
    scale = _VALUE_TOTAL / values.sum() if values.sum() > 0 else 1.0
    served = [model.new_bool_var(f"group{i}") for i in range(len(values))]
    for flag, row in zip(served, covered_by, strict=True):
        model.add(sum(chosen[j] for j in np.flatnonzero(row)) >= flag)
    model.maximize(sum(int(round(v * scale)) * flag for v, flag in zip(values, served, strict=True)))

    solver = cp_model.CpSolver()
    solver.parameters.num_workers = 1
    solver.parameters.random_seed = 0
    solver.parameters.max_deterministic_time = effort_limit
    status = solver.solve(model)
    bound = float(values.sum())
    if status == cp_model.OPTIMAL or status == cp_model.FEASIBLE:
        bound = min(bound, solver.best_objective_bound / scale)
        items = tuple(j for j, flag in zip(ids, chosen, strict=True) if solver.value(flag))
    elif status == cp_model.UNKNOWN:
        items = ()  # stopped before finding anything; the solver then reports a meaningless bound of 0
    else:
        raise RuntimeError(f"CP-SAT failed: {solver.status_name(status)}")

    value = float(CoverageObjective(problem).benefit_by_scenario(items)[0])
    proven = bool(status == cp_model.OPTIMAL)
    return ExactResult(items, value, value if proven else max(value, bound), proven)


def greedy_gap(greedy_value: float, exact: ExactResult) -> float:
    """(best possible - greedy) / best possible. If optimality was not proven, this is an upper limit on the gap."""
    if exact.upper_bound <= 0:
        return 0.0
    return max(0.0, (exact.upper_bound - greedy_value) / exact.upper_bound)


def _add_limits(
    model: cp_model.CpModel,
    chosen: list[cp_model.IntVar],
    ids: tuple[str, ...],
    cost: Mapping[str, float],
    constraints: Constraints,
) -> None:
    rupees = [int(cost[j]) for j in ids]
    model.add(sum(c * x for c, x in zip(rupees, chosen, strict=True)) <= int(min(constraints.budget, sum(rupees))))
    if constraints.max_items is not None:
        model.add(sum(chosen) <= constraints.max_items)
    if constraints.harm_cap is not None:
        harm = [round(constraints.harm.get(j, 0.0) * _HARM_SCALE) for j in ids]
        cap = round(min(constraints.harm_cap * _HARM_SCALE, sum(harm)))
        model.add(sum(h * x for h, x in zip(harm, chosen, strict=True)) <= cap)
    if constraints.min_spacing_m > 0:
        xy = np.array([constraints.positions_m[j] for j in ids], dtype=np.float64).reshape(-1, 2)
        for i in range(len(ids)):
            distance = np.hypot(*(xy[i + 1 :] - xy[i]).T)
            for k in np.flatnonzero(distance < constraints.min_spacing_m):
                model.add(chosen[i] + chosen[i + 1 + int(k)] <= 1)


def _merge_cells(problem: CoverageProblem) -> tuple[np.ndarray, np.ndarray]:
    """Merge cells covered by exactly the same candidates. Thousands of cells become a few hundred groups."""
    n_cells, n_candidates = problem.unmet_demand.shape[0], len(problem.candidate_ids)
    covered = np.zeros((n_cells, n_candidates), dtype=bool)
    owner = np.repeat(np.arange(n_candidates), np.diff(problem.link_start))
    covered[problem.link_cell, owner] = True
    value = problem.unmet_demand[:, 0].astype(np.float64)
    useful = covered.any(axis=1) & (value > 0)
    packed, group = np.unique(np.packbits(covered[useful], axis=1), axis=0, return_inverse=True)
    rows = np.unpackbits(packed, axis=1, count=n_candidates).astype(bool)
    return rows, np.bincount(group.ravel(), weights=value[useful], minlength=len(rows))
