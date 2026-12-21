"""Equity tools (engine part of M3-V24) and the preventive-visit plug-in."""

import numpy as np
import pytest
from civictrack_contracts.enums import CandidateKind
from civictrack_contracts.models import Candidate
from ct_engine.coverage_plugin import CoverageObjective, build_coverage_problem
from ct_engine.equity import (
    LAMBDAS,
    benefit_share_by_block,
    demand_weight,
    equity_frontier,
    greedy_with_min_share,
)
from ct_engine.exact import greedy_gap, solve_exact
from ct_engine.optimiser import Constraints, constrained_greedy, greedy_with_seeds
from ct_engine.preventive_plugin import PreventiveObjective
from ct_engine.scenarios import risk_adjusted
from hypothesis import given, settings
from hypothesis import strategies as st

pytestmark = pytest.mark.m3
seeds = st.integers(0, 2**32 - 1)


def additive(values):
    return lambda chosen, j: 0.0 if j in chosen else float(values[j])


def test_demand_weight_formula():
    pop, dep, crit = np.array([100.0, 100.0]), np.array([0.0, 0.5]), np.array([0.0, 30.0])
    assert demand_weight(pop, dep, crit, 0).tolist() == [100, 130]
    assert demand_weight(pop, dep, crit, 2).tolist() == [100, 230]


@settings(max_examples=200, deadline=None)
@given(seed=seeds)
def test_frontier_is_a_clean_trade_off(seed):
    rng = np.random.default_rng(seed)
    n, cells = 8, 15
    pop, dep = rng.random(cells) * 100, rng.random(cells)
    links = {f"c{i}": (np.arange(cells), rng.random((cells, 1))) for i in range(n)}
    cost = {j: float(rng.integers(1, 10)) for j in links}

    def objective(weight):
        return CoverageObjective(build_coverage_problem(links, weight[:, None], np.zeros((cells, 1))))

    def solve(lam):
        gain = objective(demand_weight(pop, dep, np.zeros(cells), lam)).gain
        return constrained_greedy(list(links), cost, gain, Constraints(budget=15)).items

    points = equity_frontier(
        solve,
        lambda s: objective(pop).benefit_by_scenario(s)[0],
        lambda s: objective(pop * dep).benefit_by_scenario(s)[0],
    )
    assert [p.equity_lambda for p in points] == list(LAMBDAS)
    for low, high in zip(points, points[1:], strict=False):
        assert high.deprived_benefit >= low.deprived_benefit - 1e-9
        assert high.efficiency <= low.efficiency + 1e-9
    for p in points:  # sharing selections between lambdas can only improve on each greedy run
        own = objective(demand_weight(pop, dep, np.zeros(cells), p.equity_lambda)).benefit_by_scenario
        assert own(p.items)[0] >= own(solve(p.equity_lambda))[0] - 1e-9


def test_frontier_moves_towards_deprived_places():
    efficiency, deprived = {"rich": 10.0, "poor": 7.0}, {"rich": 0.0, "poor": 5.0}
    points = equity_frontier(
        lambda lam: ["poor"] if lam >= 1 else ["rich"],
        lambda s: efficiency[s[0]],
        lambda s: deprived[s[0]],
    )
    assert [p.items[0] for p in points] == ["rich", "rich", "poor", "poor"]
    with pytest.raises(ValueError):
        equity_frontier(lambda lam: [], len, len, lambdas=[-1])


def test_shares_match_the_contract_fixture():
    """contracts/fixtures/decision_card.towers.json: gains 2140 and 1630 give shares 0.57 and 0.43."""
    gain = additive({"site-031": 2140, "site-017": 1630})
    blocks = {"site-031": "block-02", "site-017": "block-01", "unused": "block-03"}
    share = benefit_share_by_block(["site-031", "site-017"], gain, blocks)
    assert share == pytest.approx({"block-01": 0.43, "block-02": 0.57, "block-03": 0}, abs=0.005)
    assert set(benefit_share_by_block([], gain, blocks).values()) == {0}


def test_minimum_share_moves_money_to_the_neglected_block():
    values, cost = {"a1": 10, "a2": 9, "b1": 4}, {"a1": 1, "a2": 1, "b1": 1}
    blocks = {"a1": "A", "a2": "A", "b1": "B"}
    args = (list(values), cost, additive(values), Constraints(budget=2), blocks)
    assert greedy_with_min_share(*args, min_share=0).selection.items == ("a1", "a2")
    fair = greedy_with_min_share(*args, min_share=0.25)
    assert fair.satisfied and set(fair.selection.items) == {"a1", "b1"}
    assert fair.share_by_block["B"] == pytest.approx(4 / 14)
    impossible = greedy_with_min_share(*args, min_share=0.4)
    assert not impossible.satisfied and impossible.share_by_block["B"] == pytest.approx(4 / 14)


@settings(max_examples=300, deadline=None)
@given(seed=seeds, min_share=st.floats(0, 0.33))
def test_minimum_share_is_honoured_or_reported(seed, min_share):
    rng = np.random.default_rng(seed)
    ids = [f"c{i}" for i in range(int(rng.integers(0, 10)))]
    cost = {j: float(rng.integers(0, 10)) for j in ids}
    blocks = {j: f"block-{rng.integers(3)}" for j in ids}
    gain = additive({j: rng.integers(0, 20) for j in ids})
    limits = Constraints(budget=float(rng.integers(0, 30)), max_items=5)
    fair = greedy_with_min_share(ids, cost, gain, limits, blocks, min_share)
    chosen = fair.selection.items
    assert sum(cost[j] for j in chosen) <= limits.budget and len(chosen) <= 5
    assert set(fair.share_by_block) == set(blocks.values())
    passes = all(s >= min_share - 1e-12 for s in fair.share_by_block.values())
    assert fair.satisfied == passes


def test_minimum_share_rejects_impossible_requests():
    args = (["a", "b"], {"a": 1, "b": 1}, additive({"a": 1, "b": 1}), Constraints(budget=2), {"a": "A", "b": "B"})
    for bad in (0.6, 1.5, -0.1):
        with pytest.raises(ValueError):
            greedy_with_min_share(*args, min_share=bad)
    with pytest.raises(ValueError, match="start"):
        constrained_greedy(*args[:3], Constraints(budget=1), start=["a", "b"])


def visit(name, risk=0.2, days=3.0, cost=1000, **changes):
    payload = {"risk_30d": risk, "expected_downtime_days_if_fail": days}
    fields = dict(candidate_id=name, kind=CandidateKind.PREVENTIVE_VISIT, cost_inr=cost, group_id="b", label=name)
    return Candidate(**{**fields, "payload": payload, **changes})


def test_preventive_benefit_matches_the_formula():
    people = {"a": 100.0, "b": 50.0, "never": 10.0}
    visits = [visit("a", risk=0.3, days=4), visit("b", risk=1, days=2), visit("never", risk=0)]
    objective = PreventiveObjective(visits, people, 20_000, seed=42)
    assert objective.gain(frozenset(), "a") == pytest.approx(0.3 * 4 * 100, rel=0.03)
    assert objective.gain(frozenset({"a"}), "b") == 2 * 50
    assert objective.gain(frozenset({"a"}), "a") == objective.gain(frozenset(), "never") == 0
    assert set(objective.benefit_by_scenario(["a", "b"])) == {100, 500}
    assert objective.benefit_by_scenario([]).sum() == 0

    reordered = PreventiveObjective(visits[::-1], people, 20_000, seed=42)
    assert np.array_equal(objective.benefit_by_scenario(["a"]), reordered.benefit_by_scenario(["a"]))


def test_preventive_risk_averse_gain():
    people = {"a": 10.0, "b": 10.0}
    plain = PreventiveObjective([visit("a"), visit("b")], people, 500, seed=1)
    averse = PreventiveObjective([visit("a"), visit("b")], people, 500, seed=1, rho=0.5)
    both, one = (risk_adjusted(plain.benefit_by_scenario(s), 0.5) for s in (["a", "b"], ["a"]))
    assert averse.gain(frozenset({"a"}), "b") == pytest.approx(both - one)


def test_greedy_is_near_optimal_for_preventive_visits():
    rng = np.random.default_rng(42)
    visits = [
        visit(f"v{i:03}", rng.beta(2, 8), rng.uniform(1, 10), int(rng.integers(500, 3000))) for i in range(150)
    ]
    people = {v.candidate_id: float(rng.integers(50, 2000)) for v in visits}
    cost = {v.candidate_id: v.cost_inr for v in visits}
    objective = PreventiveObjective(visits, people, 100, seed=42)
    limits = Constraints(budget=40_000)
    exact = solve_exact(objective.as_exact_problem(), cost, limits)
    greedy = greedy_with_seeds(list(cost), cost, objective.gain, limits)
    gap = greedy_gap(greedy.value, exact)
    print(f"\npreventive greedy-vs-exact gap: {gap:.3%}, proven {exact.proven_optimal}")
    assert gap <= 0.02


@pytest.mark.parametrize(
    "bad,people,message",
    [
        (visit("a", risk=1.2), 1.0, "out of range"),
        (visit("a", days=-1), 1.0, "out of range"),
        (visit("a", days=float("nan")), 1.0, "out of range"),
        (visit("a", payload={"risk_30d": 0.1}), 1.0, "missing"),
        (visit("a", kind=CandidateKind.TOWER_SITE), 1.0, "not a preventive visit"),
        (visit("a"), -1.0, "people_weight"),
    ],
)
def test_bad_preventive_candidates_are_rejected(bad, people, message):
    with pytest.raises(ValueError, match=message):
        PreventiveObjective([bad], {"a": people}, 10, seed=1)
