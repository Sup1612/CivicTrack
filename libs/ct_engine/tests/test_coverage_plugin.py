"""Tower-coverage objective (M3-V02, M3-V03, M3-V04)."""

import numpy as np
import pytest
from ct_engine.coverage_plugin import MIN_SIGNAL_PROB, CoverageObjective, build_coverage_problem
from ct_engine.optimiser import Constraints, constrained_greedy, naive_greedy
from ct_engine.scenarios import risk_adjusted
from hypothesis import given, settings
from hypothesis import strategies as st

pytestmark = pytest.mark.m3


class World:
    """A small random problem, kept dense so the expected answers can be computed the slow, obvious way."""

    def __init__(self, seed: int) -> None:
        rng = np.random.default_rng(seed)
        self.n_cand, self.n_cells, self.n_scen = rng.integers(1, 7), rng.integers(1, 12), rng.integers(1, 6)
        shape = (self.n_cells, self.n_scen)
        self.ids = [f"site-{i}" for i in range(self.n_cand)]
        reached = rng.random((self.n_cand, self.n_cells, 1)) < 0.7
        self.prob = rng.random((self.n_cand, *shape)) * reached
        self.weight = rng.random(shape) * 100
        self.existing = rng.random(shape)
        self.cost = {j: float(rng.integers(0, 10)) for j in self.ids}
        self.budget = float(rng.integers(0, 25))

    def problem(self, dtype=np.float64):
        every_cell = np.arange(self.n_cells)
        links = {j: (every_cell, self.prob[i]) for i, j in enumerate(self.ids)}
        return build_coverage_problem(links, self.weight, self.existing, dtype)

    def brute_force(self, chosen) -> np.ndarray:
        """F_z(S) straight from the definition, one cell and one tower at a time."""
        out = np.zeros(self.n_scen)
        for z in range(self.n_scen):
            for g in range(self.n_cells):
                no_signal = before = 1 - self.existing[g, z]
                for j in chosen:
                    p = self.prob[self.ids.index(j), g, z]
                    no_signal *= 1 - (p if p >= MIN_SIGNAL_PROB else 0)
                out[z] += self.weight[g, z] * (before - no_signal)
        return out


worlds = st.integers(0, 2**32 - 1).map(World)


def subset(data, ids) -> frozenset[str]:
    return frozenset(j for j in ids if data.draw(st.booleans()))


@settings(max_examples=300, deadline=None)
@given(world=worlds, data=st.data())
def test_gain_formula_equals_brute_force(world, data):
    """One objective is reused for unrelated sets, so its internal memory is tested as well."""
    objective = CoverageObjective(world.problem())
    for _ in range(4):
        chosen, j = subset(data, world.ids), data.draw(st.sampled_from(world.ids))
        before, after = world.brute_force(chosen), world.brute_force(chosen | {j})
        assert objective.gain(chosen, j) == pytest.approx((after - before).mean(), abs=1e-9)
        np.testing.assert_allclose(objective.benefit_by_scenario(sorted(chosen)), before, atol=1e-9)


@settings(max_examples=400, deadline=None)
@given(world=worlds, data=st.data())
def test_coverage_is_monotone_and_submodular(world, data):
    objective = CoverageObjective(world.problem())
    big = subset(data, world.ids)
    small = subset(data, sorted(big))
    for j in set(world.ids) - big:
        assert objective.gain(small, j) >= objective.gain(big, j) - 1e-9
        assert objective.gain(big, j) >= 0


@settings(max_examples=300, deadline=None)
@given(world=worlds)
def test_coverage_lazy_equals_naive(world):
    limits = Constraints(budget=world.budget)
    lazy, naive = (
        solve(world.ids, world.cost, CoverageObjective(world.problem()).gain, limits)
        for solve in (constrained_greedy, naive_greedy)
    )
    assert lazy.items == naive.items
    assert lazy.value == pytest.approx(world.brute_force(lazy.items).mean(), abs=1e-9)


@settings(max_examples=200, deadline=None)
@given(world=worlds, data=st.data(), rho=st.floats(0.01, 1))
def test_risk_averse_gain_matches_its_definition(world, data, rho):
    chosen, j = subset(data, world.ids), data.draw(st.sampled_from(world.ids))
    expected = risk_adjusted(world.brute_force(chosen | {j}), rho) - risk_adjusted(
        world.brute_force(chosen), rho
    )
    gain = CoverageObjective(world.problem(), rho).gain(chosen, j)
    assert gain == pytest.approx(expected, abs=1e-9)
    assert gain >= -1e-9


@settings(max_examples=100, deadline=None)
@given(world=worlds)
def test_single_scenario_view_and_float32(world):
    full = CoverageObjective(world.problem()).benefit_by_scenario(world.ids)
    for z in range(world.n_scen):
        alone = CoverageObjective(world.problem().scenario(z)).benefit_by_scenario(world.ids)
        assert alone == pytest.approx([full[z]], abs=1e-9)
    small = CoverageObjective(world.problem(np.float32)).benefit_by_scenario(world.ids)
    np.testing.assert_allclose(small, full, rtol=1e-4, atol=1e-3)
    with pytest.raises(IndexError):
        world.problem().scenario(world.n_scen)


def test_weak_links_are_dropped():
    prob = np.array([[0.049, 0.01], [0.05, 0.01], [0.9, 0.9]])
    problem = build_coverage_problem({"a": (np.arange(3), prob)}, np.ones((3, 2)), np.zeros((3, 2)))
    assert problem.link_cell.tolist() == [1, 2]
    assert problem.link_prob.tolist() == [[0.05, 0.0], [0.9, 0.9]]


def test_no_candidates():
    problem = build_coverage_problem({}, np.ones((3, 2)), np.zeros((3, 2)))
    assert CoverageObjective(problem).benefit_by_scenario([]).tolist() == [0, 0]


ONES, ZEROS = np.ones((2, 1)), np.zeros((2, 1))


@pytest.mark.parametrize(
    "cells,prob,weight,existing,message",
    [
        ([0, 0], ONES, ONES, ZEROS, "twice"),
        ([0, 2], ONES, ONES, ZEROS, "out of range"),
        ([0, 1], ONES * 1.5, ONES, ZEROS, r"\[0, 1\]"),
        ([0, 1], ONES * np.nan, ONES, ZEROS, r"\[0, 1\]"),
        ([0], ONES, ONES, ZEROS, "shape"),
        ([0, 1], ONES, -ONES, ZEROS, "finite"),
        ([0, 1], ONES, ONES, np.zeros((3, 1)), "shape"),
    ],
)
def test_bad_coverage_inputs_are_rejected(cells, prob, weight, existing, message):
    with pytest.raises(ValueError, match=message):
        build_coverage_problem({"a": (np.array(cells), prob)}, weight, existing)
