"""Property tests for the optimiser core (M3-V02, V03, V05).

Random instances use a weighted-coverage objective with integer weights: each candidate covers some cells, and
F(S) is the total weight of the cells covered. Integers keep comparisons exact."""

import math
from dataclasses import dataclass
from itertools import combinations

import pytest
from ct_engine.optimiser import (
    Constraints,
    best_single,
    constrained_greedy,
    greedy_with_seeds,
    lazy_greedy,
    naive_greedy,
)
from hypothesis import given, settings
from hypothesis import strategies as st

pytestmark = pytest.mark.m3


@dataclass(frozen=True)
class Instance:
    covers: dict[str, frozenset[int]]
    cell_value: list[int]
    cost: dict[str, float]
    limits: Constraints

    @property
    def items(self) -> list[str]:
        return list(self.covers)

    def value(self, chosen) -> int:
        cells = frozenset().union(*(self.covers[j] for j in chosen))
        return sum(self.cell_value[c] for c in cells)

    def gain(self, chosen: frozenset[str], j: str) -> int:
        return self.value(chosen | {j}) - self.value(chosen)

    def feasible(self, chosen) -> bool:
        """Written independently of Constraints.allows so the two can disagree."""
        lim = self.limits
        return (
            sum(self.cost[j] for j in chosen) <= lim.budget
            and (lim.max_items is None or len(chosen) <= lim.max_items)
            and (lim.harm_cap is None or sum(lim.harm[j] for j in chosen) <= lim.harm_cap)
            and all(
                lim.min_spacing_m == 0
                or math.dist(lim.positions_m[a], lim.positions_m[b]) >= lim.min_spacing_m
                for a, b in combinations(chosen, 2)
            )
        )

    def optimum(self) -> int:
        n = len(self.items)
        return max(
            self.value(s) for r in range(n + 1) for s in combinations(self.items, r) if self.feasible(s)
        )


@st.composite
def instances(draw, budget_only: bool = False, max_candidates: int = 8) -> Instance:
    ids = [f"c{i}" for i in range(draw(st.integers(1, max_candidates)))]
    small = st.integers(0, 10)

    def per_candidate(strategy):
        return {j: draw(strategy) for j in ids}

    covers = per_candidate(st.frozensets(st.integers(0, 9), max_size=6))
    cell_value = draw(st.lists(small, min_size=10, max_size=10))
    cost = per_candidate(small)
    budget = draw(st.integers(0, 30))
    if budget_only:
        return Instance(covers, cell_value, cost, Constraints(budget=budget))
    limits = Constraints(
        budget=budget,
        max_items=draw(st.none() | st.integers(1, 5)),
        harm=per_candidate(small),
        harm_cap=draw(st.none() | st.integers(0, 25)),
        positions_m=per_candidate(st.tuples(small, small)),
        min_spacing_m=draw(st.integers(0, 6)),
    )
    return Instance(covers, cell_value, cost, limits)


@settings(max_examples=400, deadline=None)
@given(inst=instances(), data=st.data())
def test_objective_is_monotone_and_submodular(inst, data):
    """Confirms the generated problems satisfy what lazy greedy relies on: gains only shrink as S grows."""
    big = data.draw(st.sets(st.sampled_from(inst.items)))
    small = {j for j in big if data.draw(st.booleans())}
    for j in set(inst.items) - big:
        assert inst.gain(frozenset(small), j) >= inst.gain(frozenset(big), j) >= 0


@settings(max_examples=500, deadline=None)
@given(inst=instances())
def test_lazy_equals_naive(inst):
    args = (inst.items, inst.cost, inst.gain, inst.limits)
    assert constrained_greedy(*args) == naive_greedy(*args)


@settings(max_examples=500, deadline=None)
@given(inst=instances())
def test_constraints_never_violated(inst):
    args = (inst.items, inst.cost, inst.gain, inst.limits)
    for result in (constrained_greedy(*args), best_single(*args), greedy_with_seeds(*args)):
        assert inst.feasible(result.items)
        assert len(set(result.items)) == len(result.items)
        assert result.value == inst.value(result.items)


@settings(max_examples=300, deadline=None)
@given(inst=instances())
def test_seeds_never_hurt_and_never_beat_the_optimum(inst):
    args = (inst.items, inst.cost, inst.gain, inst.limits)
    seeded = greedy_with_seeds(*args).value
    assert max(constrained_greedy(*args).value, best_single(*args).value) <= seeded <= inst.optimum()
    assert greedy_with_seeds(*args, submodular=True) == greedy_with_seeds(*args)


@settings(max_examples=300, deadline=None)
@given(inst=instances(budget_only=True))
def test_budget_only_guarantee_holds(inst):
    args = (inst.items, inst.cost, inst.gain, inst.limits)
    best = max(constrained_greedy(*args).value, best_single(*args).value)
    assert best >= (1 - 1 / math.e) / 2 * inst.optimum() - 1e-9


def _additive(values):
    return lambda chosen, j: values[j]


def test_best_single_rescues_greedy():
    """Greedy buys the cheap candidate first, and then the valuable one no longer fits."""
    cost, gain = {"cheap": 1, "big": 10}, _additive({"cheap": 2, "big": 10})
    limits = Constraints(budget=10)
    assert constrained_greedy(["cheap", "big"], cost, gain, limits).items == ("cheap",)
    assert best_single(["cheap", "big"], cost, gain, limits).items == ("big",)
    assert greedy_with_seeds(["cheap", "big"], cost, gain, limits, seed_size=0).items == ("big",)


def test_pair_seed_finds_what_greedy_and_best_single_miss():
    cost, gain = {"a": 1, "b": 5, "c": 5}, _additive({"a": 2, "b": 6, "c": 6})
    limits = Constraints(budget=10)
    assert constrained_greedy(list(cost), cost, gain, limits).value == 8
    assert greedy_with_seeds(list(cost), cost, gain, limits).items == ("b", "c")


def test_lazy_refreshes_far_fewer_gains_than_naive():
    n = 100
    ids = [f"c{i}" for i in range(n)]
    calls = {"lazy": 0, "naive": 0}

    def counted(kind):
        def gain(chosen, j):
            calls[kind] += 1
            return n - ids.index(j)

        return gain

    limits = Constraints(budget=20)
    cost = dict.fromkeys(ids, 1)
    lazy = constrained_greedy(ids, cost, counted("lazy"), limits)
    assert lazy == naive_greedy(ids, cost, counted("naive"), limits)
    assert calls["lazy"] < calls["naive"] / 10


def test_free_and_useless_candidates():
    cost = {"free": 0, "paid": 1, "useless": 0}
    gain = _additive({"free": 1, "paid": 100, "useless": 0})
    assert lazy_greedy(list(cost), cost, gain, budget=1) == ["free", "paid"]
    assert lazy_greedy([], {}, gain, budget=1) == []


@pytest.mark.parametrize(
    "items,cost,limits,message",
    [
        (["a", "a"], {"a": 1}, Constraints(budget=1), "unique"),
        (["a"], {"a": -1}, Constraints(budget=1), "cost"),
        (["a"], {"a": float("nan")}, Constraints(budget=1), "cost"),
        (["a"], {"a": 1}, Constraints(budget=1, harm={"a": -1}), "harm"),
        (["a"], {"a": 1}, Constraints(budget=1, min_spacing_m=5), "position"),
    ],
)
def test_bad_inputs_are_rejected(items, cost, limits, message):
    with pytest.raises(ValueError, match=message):
        constrained_greedy(items, cost, _additive({"a": 1}), limits)


@pytest.mark.parametrize("bad", [{"seed_size": 3}, {"shortlist": -1}])
def test_bad_seed_options_are_rejected(bad):
    with pytest.raises(ValueError):
        greedy_with_seeds(["a"], {"a": 1}, _additive({"a": 1}), Constraints(budget=1), **bad)
