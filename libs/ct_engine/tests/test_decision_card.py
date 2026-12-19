"""Decision Card, baselines and value of information (library parts of M3-V06, V07, V08, V25, V26).

All data here is made up by `towers()`. Runs on M2's seed-42 district need the synthetic bundle."""

import hashlib
import json
from dataclasses import replace
from datetime import UTC, datetime
from uuid import UUID

import numpy as np
import pytest
from civictrack_contracts.enums import BeliefObjectKind, CandidateKind, Classification, TaskKind
from civictrack_contracts.fakes import FakeLedger
from civictrack_contracts.interfaces import Optimiser, VoiRanker
from civictrack_contracts.models import BeliefState, Candidate, DataVersionRef, DecisionCard, DecisionRequest
from ct_engine.baselines import expected_benefit, largest_first, random_baseline, take_in_order
from ct_engine.coverage_plugin import CoverageObjective, build_coverage_problem, threshold_problem
from ct_engine.decision_card import (
    LEDGER_PENDING,
    DecisionEngine,
    DecisionInputs,
    MinimumShareNotMet,
    build_card,
    classify,
    ledger_payload,
    with_ledger_ref,
)
from ct_engine.exact import solve_exact
from ct_engine.optimiser import Constraints
from ct_engine.preventive_plugin import PreventiveObjective
from ct_engine.scenarios import demand_multipliers, generator
from ct_engine.voi import CardVoiRanker, VoiTarget, propose_tasks, uncertainty

pytestmark = pytest.mark.m3
NOW = datetime(2026, 12, 19, tzinfo=UTC)
ID = UUID(int=1)
VERSIONS = [DataVersionRef(dataset="made-up", version="1", sha256="0" * 64)]
SIDE, SCENARIOS = 40, 50


def towers(n=20, seed=42, noise=0.25, rho=0.0, **request):
    """Towers on a 4 km map with two blocks, noisy signal and noisy demand."""
    rng = generator(seed, "test_map")
    row, col = np.divmod(np.arange(SIDE * SIDE), SIDE)
    centre, reach = rng.uniform(0, SIDE, (n, 2)), rng.uniform(5, 12, n)
    weight = rng.lognormal(size=(SIDE * SIDE, 1)) * demand_multipliers(seed, SIDE * SIDE, SCENARIOS)
    nothing = np.zeros_like(weight)
    links, candidates, targets, beliefs = {}, [], {}, {}
    for i in range(n):
        j = f"site-{i:02}"
        distance = np.hypot(row - centre[i, 0], col - centre[i, 1])
        cells = np.flatnonzero(distance < reach[i])
        quality = 1 + noise * rng.standard_normal((1, SCENARIOS))
        prob = np.clip((1.2 - distance[cells, None] / reach[i]) * quality, 0, 1)
        links[j] = (cells, prob)
        candidates.append(
            Candidate(
                candidate_id=j,
                kind=CandidateKind.TOWER_SITE,
                cost_inr=int(rng.integers(5, 15)) * 1_000_000,
                group_id="block-01" if centre[i, 1] < SIDE / 2 else "block-02",
                label=f"Site {i}",
            )
        )
        cell = f"r{int(centre[i, 0])}c{int(centre[i, 1])}"
        targets[j] = VoiTarget(TaskKind.SIGNAL_CHECK, BeliefObjectKind.CELL, cell)
        beliefs[j] = [belief(0.3, 0.7)]
    problem = build_coverage_problem(links, weight, nothing)
    villages = build_coverage_problem(links, (weight > 2).astype(float), nothing)
    inputs = DecisionInputs(
        objective=CoverageObjective(problem, rho),
        exact_problem=threshold_problem(problem),
        data_versions=VERSIONS,
        beliefs=beliefs,
        baseline_objectives={"village_count": CoverageObjective(villages)},
        positions_m={f"site-{i:02}": tuple(centre[i] * 100) for i in range(n)},
        min_spacing_m=500,
        voi_targets=targets,
        verification_cost_inr={"signal_check": 200},
    )
    fields = dict(module="reach", problem="tower_siting", district_id="demo", budget_inr=40_000_000)
    req = DecisionRequest(**{**fields, "n_scenarios": SCENARIOS, "risk_rho": rho, **request})
    return req, candidates, inputs


def belief(low, high):
    return BeliefState(
        object_kind="cell", object_id="r1c1", p_good=0.5, ci_low=low, ci_high=high, n_effective_votes=1, updated_at=NOW
    )


@pytest.fixture(scope="module")
def card():
    return build_card(*towers(), decision_id=ID, now=NOW)


def test_card_follows_the_contract(card):
    assert DecisionCard.model_validate_json(card.model_dump_json()) == card
    names = [b.name for b in card.baselines]
    assert names == ["random", "largest_first", "village_count", "exact_ilp"]
    assert card.disclaimer and card.data_versions == VERSIONS and card.ledger_ref == LEDGER_PENDING
    assert 0 <= card.greedy_vs_exact_gap <= 0.10


def test_unproven_exact_answer_is_left_out(monkeypatch):
    monkeypatch.setattr(
        "ct_engine.decision_card.solve_exact", lambda *args, **_: solve_exact(*args, effort_limit=1e-6)
    )
    card = build_card(*towers())
    assert card.greedy_vs_exact_gap is None
    assert "exact_ilp" not in {b.name for b in card.baselines}


def test_card_numbers_add_up(card):
    assert len(card.actions) >= 2
    assert sum(a.expected_gain for a in card.actions) == pytest.approx(card.expected_benefit)
    assert card.cost_inr == sum(a.cost_inr for a in card.actions) <= card.request.budget_inr
    assert sum(card.equity_by_block.values()) == pytest.approx(1)
    assert set(card.equity_by_block) == {"block-01", "block-02"}
    assert 0 < card.p10_benefit < card.expected_benefit
    assert all(a.p10_gain <= a.expected_gain for a in card.actions)
    assert card.evidence_confidence == pytest.approx(0.6)


def test_recommended_plan_beats_the_simple_methods(card):
    simple = {b.name: b.expected_gain for b in card.baselines if b.name != "exact_ilp"}
    assert card.expected_benefit >= max(simple.values())


def test_same_seed_gives_the_same_card(card):
    req, candidates, inputs = towers()
    again = build_card(req, candidates[::-1], inputs, decision_id=ID, now=NOW)
    assert again.model_dump_json() == card.model_dump_json()


def test_ledger_payload_matches_the_stored_card(card):
    """Uses the contract's FakeLedger. M1's real append does not exist yet."""

    async def append():
        return await FakeLedger().append("decision_card", str(card.decision_id), ledger_payload(card))

    import asyncio

    entry = asyncio.run(append())
    stored = with_ledger_ref(card, entry.seq)
    assert stored.ledger_ref == "ledger:0" and card.ledger_ref == LEDGER_PENDING
    reread = DecisionCard.model_validate_json(stored.model_dump_json())
    body = json.dumps(ledger_payload(reread), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    assert hashlib.sha256(body.encode()).hexdigest() == entry.payload_hash


def test_frequencies_and_labels(card):
    assert {a.classification for a in card.actions} >= {Classification.NO_REGRET, Classification.BET}
    for a in card.actions:
        assert a.classification == classify(a.selection_frequency)
    limits = [classify(f) for f in (0.8, 0.79, 0.2, 0.19)]
    assert limits == ["no_regret", "bet", "bet", "marginal"]


def test_certain_scenarios_leave_nothing_to_verify():
    req, candidates, inputs = towers(noise=0)
    same_everywhere = inputs.objective.problem
    frozen = replace(same_everywhere, unmet_demand=same_everywhere.unmet_demand[:, :1].repeat(SCENARIOS, axis=1))
    inputs = replace(inputs, objective=CoverageObjective(frozen), exact_problem=threshold_problem(frozen))
    card = build_card(req, candidates, inputs)
    assert {a.selection_frequency for a in card.actions} <= {0.0, 1.0}
    assert card.pending_verification == []
    assert card.p10_benefit == pytest.approx(card.expected_benefit)


def test_limits_reach_the_plan():
    one = build_card(*towers(max_items=1))
    assert len(one.actions) == 1
    req, candidates, inputs = towers(harm_cap=3)
    harmful = [c.model_copy(update={"harm": 2.0}) for c in candidates]
    capped = build_card(req, harmful, inputs)
    assert capped.harm == 2 and len(capped.actions) == 1
    nothing = build_card(*towers(budget_inr=0))
    assert nothing.actions == [] and nothing.expected_benefit == nothing.evidence_confidence == 0
    assert set(nothing.equity_by_block.values()) == {0}


def test_minimum_share_is_met_or_refused():
    card = build_card(*towers(min_benefit_share_per_block=0.35))
    assert min(card.equity_by_block.values()) >= 0.35
    with pytest.raises(MinimumShareNotMet, match="worst-off block"):
        build_card(*towers(min_benefit_share_per_block=0.5))


def test_risk_averse_card_still_reports_plain_expectations():
    card = build_card(*towers(rho=0.5, min_benefit_share_per_block=0.2))
    assert sum(a.expected_gain for a in card.actions) == pytest.approx(card.expected_benefit)
    assert min(card.equity_by_block.values()) >= 0.2


def test_preventive_visits_use_the_same_card():
    rng = np.random.default_rng(1)
    visits = [
        Candidate(
            candidate_id=f"v{i}",
            kind=CandidateKind.PREVENTIVE_VISIT,
            cost_inr=1000,
            group_id="b",
            label=f"v{i}",
            payload={"risk_30d": float(rng.random()), "expected_downtime_days_if_fail": 5},
        )
        for i in range(12)
    ]
    objective = PreventiveObjective(visits, dict.fromkeys([v.candidate_id for v in visits], 100.0), 30, seed=42)
    inputs = DecisionInputs(objective, objective.as_exact_problem(), VERSIONS)
    req = DecisionRequest(
        module="care", problem="preventive_visits", district_id="demo", budget_inr=4000, n_scenarios=30
    )
    engine: Optimiser = DecisionEngine()
    card = engine.run(req, visits, inputs)
    assert len(card.actions) == 4 and card.greedy_vs_exact_gap == pytest.approx(0, abs=1e-9)
    assert card.evidence_confidence == 0  # no beliefs supplied, so no evidence is claimed
    with pytest.raises(TypeError):
        engine.run(req, visits, None)


def test_mismatched_inputs_are_refused():
    req, candidates, inputs = towers()
    cases = [
        (req, candidates[1:], inputs, "do not match"),
        (req.model_copy(update={"n_scenarios": 10}), candidates, inputs, "scenarios"),
        (req, candidates, replace(inputs, baseline_objectives={}), "village_count"),
        (req, candidates, replace(inputs, baseline_scores={"nearest_first": {"x": 1.0}}), "baseline score"),
        (req.model_copy(update={"problem": "preventive_visits"}), candidates, inputs, "kind"),
    ]
    for bad_req, bad_candidates, bad_inputs, message in cases:
        with pytest.raises(ValueError, match=message):
            build_card(bad_req, bad_candidates, bad_inputs)
    with pytest.raises(NotImplementedError):
        build_card(req.model_copy(update={"problem": "cascade_repairs"}), candidates, inputs)


def test_baselines_on_a_small_example():
    links = {"big": (np.arange(4), np.ones((4, 1))), "twin": (np.arange(1, 4), np.ones((3, 1)))}
    links["apart"] = (np.array([4, 5]), np.ones((2, 1)))
    objective = CoverageObjective(build_coverage_problem(links, np.ones((6, 1)), np.zeros((6, 1))))
    cost, limits = dict.fromkeys(links, 1.0), Constraints(budget=2)
    assert largest_first(objective, cost, limits) == ("big", "twin")  # blind to the overlap
    assert expected_benefit(objective, ("big", "twin")) == 4
    assert take_in_order(["apart", "twin", "big"], cost, limits) == ("apart", "twin")
    assert 4 < random_baseline(objective, cost, limits, seed=1) < 6  # pairs are worth 4, 5 or 6


def test_supplied_rankings_become_baselines():
    req, candidates, inputs = towers()
    score = {c.candidate_id: float(i) for i, c in enumerate(candidates)}
    card = build_card(req, candidates, replace(inputs, baseline_scores={"nearest_first": score}))
    assert "nearest_first" in {b.name for b in card.baselines}


def test_tasks_are_ranked_by_uncertainty_per_rupee(card):
    tasks = card.pending_verification
    scores = [t.value_score for t in tasks]
    assert tasks and scores == sorted(scores, reverse=True)
    assert {t.kind for t in tasks} == {TaskKind.SIGNAL_CHECK}
    assert all(t.created_by_decision_id == ID for t in tasks)
    assert [uncertainty(f) for f in (0, 0.5, 1)] == [0, 1, 0]


def test_task_rules():
    cell, edge = BeliefObjectKind.CELL, BeliefObjectKind.EDGE
    targets = {
        "sure": VoiTarget(TaskKind.SIGNAL_CHECK, cell, "r0c0"),
        "unsure": VoiTarget(TaskKind.SIGNAL_CHECK, cell, "r1c1"),
        "same_cell": VoiTarget(TaskKind.SIGNAL_CHECK, cell, "r1c1"),
        "pricey": VoiTarget(TaskKind.CULVERT_PHOTO, edge, "e1"),
    }
    frequency = {"sure": 1.0, "unsure": 0.5, "same_cell": 0.9, "pricey": 0.5}
    costs = {"signal_check": 100, "culvert_photo": 400}
    tasks = propose_tasks(frequency, targets, costs, ID)
    assert [(t.target_id, t.value_score) for t in tasks] == [("r1c1", 0.01), ("e1", 0.0025)]
    assert tasks == propose_tasks(frequency, targets, costs, ID)
    assert len(propose_tasks(frequency, targets, costs, ID, max_tasks=1)) == 1
    with pytest.raises(ValueError, match="> 0"):
        propose_tasks(frequency, targets, {"signal_check": 0, "culvert_photo": 1}, ID)
    with pytest.raises(ValueError, match="random sampler"):
        VoiTarget(TaskKind.CLOSURE_AUDIT, BeliefObjectKind.ASSET, "a")


def test_ranker_protocol_on_an_existing_card(card):
    _, _, inputs = towers()
    costs = {"signal_check": 200}
    ranker: VoiRanker = CardVoiRanker(inputs.voi_targets)
    from_card = {t.task_id for t in ranker.rank_tasks(card, costs)}
    assert from_card < {t.task_id for t in card.pending_verification}  # the card hides the near misses
    everything = dict.fromkeys(inputs.voi_targets, 0.5)
    assert len(CardVoiRanker(inputs.voi_targets, everything).rank_tasks(card, costs)) > len(from_card)
