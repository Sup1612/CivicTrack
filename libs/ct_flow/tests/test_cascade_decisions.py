"""Repair units, cascade decisions and the greedy-versus-exact comparison (M3-V29, V30, V31)."""

from dataclasses import replace
from datetime import UTC, datetime
from itertools import product

import numpy as np
import pytest
from civictrack_contracts.models import BeliefState, DataVersionRef, DecisionRequest
from ct_engine import cascade_plugin
from ct_engine.cascade_plugin import CascadeObjective
from ct_engine.decision_card import build_card
from ct_engine.optimiser import Constraints, constrained_greedy
from ct_flow.blockage import possibly_blocked
from ct_flow.bundles import downstream_bundles, repair_units
from ct_flow.graph import FlowEdge, FlowGraph, FlowNode
from ct_flow.optimise import CascadeWorld, RepairEvaluator, pareto, prepare
from ct_flow.rainfall import storm_scenarios
from ct_flow.study import random_cascade, run, table

pytestmark = pytest.mark.m3
NOW = datetime(2026, 12, 19, tzinfo=UTC)


def belief(edge, p):
    return BeliefState(object_kind="edge", object_id=edge, p_good=p, ci_low=max(0, p - 0.2), ci_high=min(1, p + 0.2),
                       n_effective_votes=2, updated_at=NOW)  # fmt: skip


class SamplerDouble:
    """Test double only; M2's real BeliefSampler is not implemented yet."""

    def draw(self, beliefs, n, seed):
        return np.random.default_rng(seed).random((n, len(beliefs))) < [b.p_good for b in beliefs]


def request(**changes):
    fields = dict(module="flow", problem="cascade_repairs", district_id="demo", budget_inr=2_000_000, n_scenarios=20)
    return DecisionRequest(**{**fields, **changes})


def make_world(graph, beliefs):
    blocks = {e.edge_id: f"block-{i % 2 + 1:02}" for i, e in enumerate(graph.edges)}
    versions = [DataVersionRef(dataset="made-up", version="1", sha256="0" * 64)]
    return CascadeWorld(graph, {e: belief(e, p) for e, p in beliefs.items()}, blocks, versions)


def series_graph():
    """A full tank above a village drains through two culverts in a row; side land joins between them."""
    nodes = [
        FlowNode("tank", "tank", 1000, 1000, 2e6, exposed_households=100, x_m=700_000, y_m=1_460_000),
        FlowNode("mid", "junction", catchment_m2=1000, exposed_households=100, x_m=700_500, y_m=1_460_000),
        FlowNode("out", "junction", x_m=701_000, y_m=1_460_000),
    ]
    side = FlowNode("side", "tank", 1000, 1000, 1e5, exposed_households=20)
    edges = [
        FlowEdge("up", "tank", "mid", 50, repair_cost_inr=1_000_000, displaced_households=3, encroachment_m2=10),
        FlowEdge("down", "mid", "out", 50, repair_cost_inr=1_000_000, displaced_households=2, encroachment_m2=90),
        FlowEdge("decoy", "side", "out", 50, repair_cost_inr=500_000, displaced_households=1),
    ]
    return FlowGraph([*nodes, side], edges)


SERIES = {"up": 0.0, "down": 0.0, "decoy": 0.0}


# ---------------------------------------------------------------- units and bundles
def test_plain_channels_become_one_unit():
    nodes = [FlowNode("t", "tank", 10), *(FlowNode(n, "culvert") for n in "abc"), FlowNode("u", "tank", 10)]
    edges = [FlowEdge(f"{a}{b}", a, b, 1) for a, b in ("ta", "ab", "bc", "cu")]
    graph = FlowGraph(nodes, edges)
    assert [u.edge_ids for u in repair_units(graph, ["cu", "ab"])] == [("ab", "cu")]
    assert [u.edge_ids for u in repair_units(graph, ["ta", "ab", "bc", "cu"])] == [("ta", "ab", "bc", "cu")]
    with pytest.raises(ValueError, match="unknown"):
        repair_units(graph, ["zz"])


def test_units_never_overlap_and_bundles_follow_the_water():
    for seed in range(30):
        graph = random_cascade(seed, 8)
        blocked = [e.edge_id for i, e in enumerate(graph.edges) if (seed * 7 + i * i) % 3]
        units = repair_units(graph, blocked)
        assert sorted(e for u in units for e in u.edge_ids) == sorted(blocked)
        assert all(len(b) > 1 for b in downstream_bundles(graph, units))
    graph = series_graph()
    units = repair_units(graph, ["up", "down", "decoy"])
    assert [u.edge_ids for u in units] == [("decoy",), ("down",), ("up",)]  # land drains in at "mid"
    assert downstream_bundles(graph, units) == [frozenset({"unit-up", "unit-down"})]


# ---------------------------------------------------------------- V29 series bottleneck
def test_series_bottleneck_greedy_loses():
    world = make_world(series_graph(), SERIES)
    candidates, inputs = prepare(request(), world, SamplerDouble())
    objective = inputs.objective
    both, up, down = (objective.benefit_by_scenario(s).mean() for s in (["unit-up", "unit-down"], ["unit-up"], ["unit-down"]))
    assert up == pytest.approx(0, abs=1e-6) and 0 <= down < 0.01 * both
    card = build_card(request(), candidates, inputs)
    assert {a.candidate_id for a in card.actions} == {"unit-up", "unit-down"}
    by_name = {b.name: b.expected_gain for b in card.baselines}
    print(f"\nseries bottleneck: greedy loses {card.greedy_vs_exact_gap:.0%}")
    assert card.greedy_vs_exact_gap > 0.5 and by_name["greedy"] < by_name["exact_ilp"]
    assert by_name["exact_ilp"] == pytest.approx(card.expected_benefit)
    gains = {a.candidate_id: a.expected_gain for a in card.actions}
    assert sum(gains.values()) == pytest.approx(card.expected_benefit)
    assert gains["unit-up"] > 0.4 * card.expected_benefit  # both repairs share the credit


# ---------------------------------------------------------------- V30 harm cap and privacy
def test_harm_cap_and_aggregate_counts_only():
    world = make_world(series_graph(), {"up": 0.3, "down": 0.4, "decoy": 0.5})
    for cap in (0, 1, 4.5, 6):
        req = request(harm_cap=cap, budget_inr=10_000_000)
        candidates, inputs = prepare(req, world, SamplerDouble())
        card = build_card(req, candidates, inputs)
        assert card.harm <= cap
    assert card.harm == 6 and {b.name for b in card.baselines} >= {"random", "largest_first", "centrality", "catchment_rank"}
    assert {t.kind for t in card.pending_verification} == {"culvert_photo"}
    assert {t.target_id for t in card.pending_verification} <= {"up", "down", "decoy"}
    assert all(set(c.payload) == {"edge_ids"} for c in candidates)
    text = card.model_dump_json().lower()
    assert not any(word in text for word in ("owner", "parcel", "survey_no", "resident"))


# ---------------------------------------------------------------- V31 solver checks
def brute_force(objective, cost, limits):
    best = 0.0
    ids = objective.candidate_ids
    for choice in product([0, 1], repeat=len(ids)):
        plan = [j for j, c in zip(ids, choice, strict=True) if c]
        if sum(cost[j] for j in plan) <= limits.budget:
            best = max(best, objective.benefit_by_scenario(plan).mean())
    return best


def objective_for(seed, n_scenarios=4):
    graph = random_cascade(seed, 6)
    blocked = [e.edge_id for e in graph.edges if e.edge_id.endswith("b") or seed % 2]
    units = repair_units(graph, blocked)
    state = np.random.default_rng(seed).random((len(graph.edges), n_scenarios)) < 0.8
    state &= np.array([[e.edge_id in blocked] for e in graph.edges])
    evaluator = RepairEvaluator(graph, units, storm_scenarios(seed, n_scenarios), state)
    ids = [u.unit_id for u in units]
    cost = {j: 100_000 * (i % 4 + 1) for i, j in enumerate(ids)}
    return CascadeObjective(ids, lambda c: evaluator.benefits(c)[0], n_scenarios, downstream_bundles(graph, units)), cost


@pytest.mark.parametrize("seed", range(6))
def test_exact_solver_equals_brute_force(seed):
    objective, cost = objective_for(seed)
    limits = Constraints(0.5 * sum(cost.values()))
    exact = objective.solve(cost, limits)
    assert exact.proven_optimal
    assert exact.value == pytest.approx(brute_force(objective, cost, limits))
    for z in range(2):
        single = objective.for_scenario(z)
        assert single.solve(cost, limits).value == pytest.approx(brute_force(single, cost, limits))


def test_risk_averse_solution_is_the_best_by_its_own_score():
    objective, cost = objective_for(1, n_scenarios=20)
    objective.rho = 0.7
    limits = Constraints(0.5 * sum(cost.values()))
    exact = objective.solve(cost, limits)
    greedy = constrained_greedy(list(cost), cost, objective.gain, limits)
    assert exact.value >= greedy.value - 1e-9


def test_bundle_solver_for_large_networks(monkeypatch):
    """With enumeration switched off, the simplified solver must still see the series bottleneck."""
    monkeypatch.setattr(cascade_plugin, "ENUMERATION_LIMIT", 0)
    world = make_world(series_graph(), SERIES)
    candidates, inputs = prepare(request(), world, SamplerDouble())
    card = build_card(request(), candidates, inputs)
    assert {a.candidate_id for a in card.actions} == {"unit-up", "unit-down"}
    assert card.greedy_vs_exact_gap is None and "exact_ilp" not in {b.name for b in card.baselines}
    quality = []
    for seed in range(10):
        objective, cost = objective_for(seed)
        limits = Constraints(0.5 * sum(cost.values()))
        simplified = objective.solve(cost, limits)
        assert not simplified.proven_optimal
        best = brute_force(objective, cost, limits)
        if best > 0:
            quality.append(simplified.value / best)
    print(f"\nbundle solver reaches {np.mean(quality):.1%} of the best plan on average, worst {min(quality):.1%}")
    assert np.mean(quality) >= 0.9


def test_study_is_repeatable():
    first = run(12, workers=2)
    assert first == run(12, workers=2) and all(0 <= o.seeded_gap <= o.greedy_gap + 1e-9 for o in first)
    assert "90th percentile" in table(first)


# ---------------------------------------------------------------- objectives, inputs
def test_pareto_front_has_no_dominated_plan():
    graph = series_graph()
    world = make_world(graph, {"up": 0.2, "down": 0.2, "decoy": 0.2})
    front = pareto(request(), world, SamplerDouble())
    flood, water = [p[1] for p in front], [p[2] for p in front]
    assert flood == sorted(flood, reverse=True) and water == sorted(water)
    best = build_card(request(), *prepare(request(), world, SamplerDouble())).expected_benefit
    assert front[0][1] == pytest.approx(best)
    water_card = build_card(
        req := request(objective_variant="water_security"), *prepare(req, world, SamplerDouble())
    )
    assert water_card.expected_benefit == pytest.approx(max(water), abs=1e-6)


def test_input_checks():
    world = make_world(series_graph(), SERIES)
    with pytest.raises(ValueError, match="objective_variant"):
        prepare(request(objective_variant="village_count"), world, SamplerDouble())
    candidates, inputs = prepare(request(), world, SamplerDouble())
    with pytest.raises(ValueError, match="baselines"):
        build_card(request(), candidates, replace(inputs, baseline_scores={}))
    with pytest.raises(ValueError, match="spacing"):
        inputs.objective.solve({c.candidate_id: 1 for c in candidates}, Constraints(1, min_spacing_m=5))
    assert possibly_blocked({"a": belief("a", 0.95), "b": belief("b", 0.5)}) == ["b"]
    nothing = make_world(series_graph(), {"up": 1.0})
    card = build_card(request(), *prepare(request(), nothing, SamplerDouble()))
    assert card.actions == [] and card.expected_benefit == 0
