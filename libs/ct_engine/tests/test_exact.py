"""Exact solver and greedy-vs-exact gap (engine part of M3-V22)."""

import math
from itertools import combinations

import numpy as np
import pytest
from ct_engine.coverage_plugin import CoverageObjective, build_coverage_problem, threshold_problem
from ct_engine.exact import ExactResult, greedy_gap, solve_exact
from ct_engine.optimiser import Constraints, greedy_with_seeds
from hypothesis import given, settings
from hypothesis import strategies as st

pytestmark = pytest.mark.m3


def yes_no_problem(covers, value):
    links = {j: (np.array(cells, dtype=int), np.ones((len(cells), 1))) for j, cells in covers.items()}
    weight = np.array(value, dtype=float)[:, None]
    return build_coverage_problem(links, weight, np.zeros_like(weight))


def random_towers(seed, n_candidates, side=30):
    """Towers on a side x side map of 100 m cells, each reaching cells within a random radius."""
    rng = np.random.default_rng(seed)
    y, x = np.divmod(np.arange(side * side), side)
    centre = rng.uniform(0, side, (n_candidates, 2))
    reach = rng.uniform(3, 9, n_candidates)
    covers = {
        f"t{i:02}": np.flatnonzero(np.hypot(x - centre[i, 0], y - centre[i, 1]) < reach[i])
        for i in range(n_candidates)
    }
    cost = {j: int(rng.integers(5, 15)) for j in covers}
    positions = {j: tuple(centre[i] * 100) for i, j in enumerate(covers)}
    return yes_no_problem(covers, rng.lognormal(size=side * side)), cost, positions


@settings(max_examples=150, deadline=None)
@given(seed=st.integers(0, 2**32 - 1))
def test_exact_equals_trying_every_subset(seed):
    rng = np.random.default_rng(seed)
    n = int(rng.integers(1, 8))
    covers = {f"c{i}": np.flatnonzero(rng.random(10) < 0.4) for i in range(n)}
    value = rng.random(10) * 50 * (rng.random(10) < 0.8)
    cost = {j: int(rng.integers(0, 10)) for j in covers}
    harm = {j: float(rng.integers(0, 10)) / 4 for j in covers}
    xy = {j: tuple(rng.integers(0, 8, 2).tolist()) for j in covers}
    limits = Constraints(
        budget=int(rng.integers(0, 25)),
        max_items=int(rng.integers(1, 5)) if rng.random() < 0.5 else None,
        harm=harm,
        harm_cap=float(rng.integers(0, 6)) if rng.random() < 0.5 else None,
        positions_m=xy,
        min_spacing_m=float(rng.integers(0, 5)),
    )

    def feasible(s):
        return (
            sum(cost[j] for j in s) <= limits.budget
            and (limits.max_items is None or len(s) <= limits.max_items)
            and (limits.harm_cap is None or sum(harm[j] for j in s) <= limits.harm_cap)
            and all(math.dist(xy[a], xy[b]) >= limits.min_spacing_m for a, b in combinations(s, 2))
        )

    best = max(
        value[sorted(set().union(*(covers[j].tolist() for j in s)))].sum()
        for r in range(n + 1)
        for s in combinations(covers, r)
        if feasible(s)
    )
    result = solve_exact(yes_no_problem(covers, value), cost, limits)
    assert result.proven_optimal and feasible(result.items)
    assert result.value == result.upper_bound == pytest.approx(best, rel=1e-6, abs=1e-9)


def test_greedy_is_close_to_exact_on_tower_maps():
    """Spec target: greedy reaches at least 90% of exact on instances of up to 25 candidates."""
    gaps = []
    for seed in range(30):
        problem, cost, positions = random_towers(seed, 25)
        limits = Constraints(budget=50, positions_m=positions, min_spacing_m=300)
        exact = solve_exact(problem, cost, limits)
        greedy = greedy_with_seeds(list(cost), cost, CoverageObjective(problem).gain, limits)
        assert exact.proven_optimal and greedy.value <= exact.value * (1 + 1e-6)
        gaps.append(greedy_gap(greedy.value, exact))
    print(f"\ngreedy-vs-exact gap: mean {np.mean(gaps):.2%}, worst {max(gaps):.2%}")
    assert max(gaps) <= 0.10


@pytest.mark.parametrize("effort,finds_something", [(1e-6, False), (0.05, True)])
def test_unfinished_search_reports_an_honest_bound(effort, finds_something):
    """Scattered cells make a far harder puzzle than a map, so the search really does stop early."""
    rng = np.random.default_rng(0)
    covers = {f"c{i}": np.flatnonzero(rng.random(200) < 0.1) for i in range(40)}
    problem, cost = yes_no_problem(covers, np.ones(200)), dict.fromkeys(covers, 1)
    early = solve_exact(problem, cost, Constraints(budget=10), effort_limit=effort)
    later = solve_exact(problem, cost, Constraints(budget=10), effort_limit=1)
    assert not early.proven_optimal and bool(early.items) == finds_something
    assert early.value < later.value <= early.upper_bound


def test_huge_problems_are_not_attempted(monkeypatch):
    monkeypatch.setattr("ct_engine.exact.MAX_GROUPS", 10)
    problem, cost, _ = random_towers(0, 25)
    skipped = solve_exact(problem, cost, Constraints(budget=50))
    assert skipped.items == () and not skipped.proven_optimal and skipped.upper_bound > 0


def test_gap_definition_matches_the_contract_fixture():
    """contracts/fixtures/decision_card.towers.json: greedy 3770, exact 3810, gap 0.0105."""
    assert greedy_gap(3770, ExactResult((), 3810, 3810, True)) == pytest.approx(0.0105, abs=5e-5)
    assert greedy_gap(0, ExactResult((), 0, 0, True)) == 0


def test_threshold_uses_average_probability_and_unmet_demand():
    prob = np.array([[0.4, 0.6], [0.3, 0.6], [0.9, 0.9]])
    weight = np.full((4, 2), 10.0)
    existing = np.array([[0, 0], [0, 0], [0.5, 0.7], [0, 0]])
    cells = np.array([0, 1, 2])
    original = build_coverage_problem({"a": (cells, prob), "b": (cells, prob[::-1])}, weight, existing)
    yes_no = threshold_problem(original)
    assert yes_no.link_start.tolist() == [0, 2, 4]
    assert yes_no.link_cell.tolist() == [0, 2, 0, 2]
    assert yes_no.unmet_demand.ravel().tolist() == pytest.approx([10, 10, 4, 10])


def test_exact_rejects_wrong_inputs():
    fuzzy = build_coverage_problem({"a": (np.array([0]), np.array([[0.7]]))}, np.ones((1, 1)), np.zeros((1, 1)))
    with pytest.raises(ValueError, match="yes/no"):
        solve_exact(fuzzy, {"a": 1}, Constraints(budget=1))
    with pytest.raises(ValueError, match="whole rupees"):
        solve_exact(threshold_problem(fuzzy), {"a": 1.5}, Constraints(budget=1))
    for bad in (Constraints(budget=-1), Constraints(budget=1, harm_cap=-1)):
        with pytest.raises(ValueError, match=">= 0"):
            solve_exact(threshold_problem(fuzzy), {"a": 1}, bad)
