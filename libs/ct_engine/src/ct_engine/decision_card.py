"""OWNER: M3. Assemble DecisionCard (contracts.models.DecisionCard) from scenario results + baselines.

How the numbers are defined:
- An action's expected_gain is what it added at the moment it was chosen, so the gains add up to the total.
  Cascade repairs need each other, so there the gain is averaged over different orders (shared_gains).
- selection_frequency: each scenario is solved on its own, as if it were certain. The frequency is the share of
  scenarios whose solution contains the candidate. The minimum block share is not applied in those solves.
- greedy_vs_exact_gap compares greedy and exact on the same yes/no problem. The exact_ilp baseline takes that exact
  selection and scores it on the card's scenarios, so it can be slightly lower than the recommended plan.
  If the solver could not prove its answer is the best one, the gap is None and exact_ilp is left out.
- For cascades the recommended plan is the exact one, and the gap says how much plain greedy would lose.
"""

from collections import Counter
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import numpy as np
from civictrack_contracts.enums import CandidateKind, Classification, ProblemKind
from civictrack_contracts.models import (
    ActionResult,
    BaselineResult,
    BeliefState,
    Candidate,
    DataVersionRef,
    DecisionCard,
    DecisionRequest,
)

from ct_engine.baselines import expected_benefit, highest_first, largest_first, random_baseline, take_in_order
from ct_engine.cascade_plugin import CascadeObjective
from ct_engine.coverage_plugin import CoverageObjective, CoverageProblem
from ct_engine.equity import greedy_with_min_share
from ct_engine.exact import ExactResult, greedy_gap, solve_exact
from ct_engine.optimiser import Constraints, best_single, constrained_greedy, greedy_with_seeds
from ct_engine.scenarios import Objective, p10, risk_adjusted
from ct_engine.voi import VoiTarget, propose_tasks

LEDGER_PENDING = "pending"
"""Placeholder for ledger_ref until the card has been appended to M1's ledger."""

# Problem -> (candidate kind, baselines the module must supply).
_PROBLEMS: dict[ProblemKind, tuple[CandidateKind, tuple[str, ...]]] = {
    ProblemKind.TOWER_SITING: (CandidateKind.TOWER_SITE, ("village_count",)),
    ProblemKind.PREVENTIVE_VISITS: (CandidateKind.PREVENTIVE_VISIT, ()),
    ProblemKind.CASCADE_REPAIRS: (CandidateKind.CULVERT_BUNDLE, ("largest_first", "centrality", "catchment_rank")),
}


EXACT_EFFORT = 1.0
"""CP-SAT effort per card. Enough for a sub-region; a whole district stays unproven and is then left out."""
_THREADS = 4


class MinimumShareNotMet(ValueError):
    """No plan giving every block the requested minimum share was found."""


@dataclass(frozen=True)
class DecisionInputs:
    """Everything a module prepares for one run. This is the `world` argument of the Optimiser protocol."""

    objective: Objective
    exact_problem: CoverageProblem | None
    """Yes/no version of the same problem (threshold_problem or as_exact_problem). None for a CascadeObjective,
    which brings its own solver."""
    data_versions: Sequence[DataVersionRef]
    beliefs: Mapping[str, Sequence[BeliefState]] = field(default_factory=dict)
    """Beliefs behind each candidate. A candidate without any counts as zero evidence confidence."""
    baseline_objectives: Mapping[str, Objective] = field(default_factory=dict)
    """Baselines that optimise something else, such as village_count."""
    baseline_scores: Mapping[str, Mapping[str, float]] = field(default_factory=dict)
    """Baselines that go by a ranking, highest score first, such as nearest_first or centrality."""
    positions_m: Mapping[str, tuple[float, float]] = field(default_factory=dict)
    min_spacing_m: float = 0.0
    voi_targets: Mapping[str, VoiTarget] = field(default_factory=dict)
    verification_cost_inr: Mapping[str, int] = field(default_factory=dict)


class DecisionEngine:
    """Implements the Optimiser protocol."""

    def run(self, req: DecisionRequest, candidates: Sequence[Candidate], world: Any) -> DecisionCard:
        if not isinstance(world, DecisionInputs):
            raise TypeError("world must be a DecisionInputs")
        return build_card(req, candidates, world)


def build_card(
    req: DecisionRequest,
    candidates: Sequence[Candidate],
    inputs: DecisionInputs,
    decision_id: UUID | None = None,
    now: datetime | None = None,
) -> DecisionCard:
    """Solve and explain. decision_id can be given because the API hands it out before the run starts."""
    _check(req, candidates, inputs)
    decision_id = decision_id or uuid4()
    objective = inputs.objective
    by_id = {c.candidate_id: c for c in sorted(candidates, key=lambda c: c.candidate_id)}
    ids = list(by_id)
    cost: dict[str, float] = {j: c.cost_inr for j, c in by_id.items()}
    limits = Constraints(
        budget=req.budget_inr,
        max_items=req.max_items,
        harm={j: c.harm for j, c in by_id.items()},
        harm_cap=req.harm_cap,
        positions_m=inputs.positions_m,
        min_spacing_m=inputs.min_spacing_m,
    )

    selected = _select(req, objective, ids, cost, limits, {j: c.group_id for j, c in by_id.items()})
    frequency = selection_frequency(objective, ids, cost, limits)
    actions = _actions(objective, selected, by_id, frequency)
    baselines, gap = _compare(req, inputs, ids, cost, limits)
    benefit = objective.benefit_by_scenario(selected)
    total = sum(a.expected_gain for a in actions)

    return DecisionCard(
        decision_id=decision_id,
        request=req,
        actions=actions,
        expected_benefit=float(benefit.mean()),
        p10_benefit=p10(benefit),
        cost_inr=sum(a.cost_inr for a in actions),
        harm=sum(by_id[j].harm for j in selected),
        equity_by_block={
            block: sum(a.expected_gain for a in actions if a.group_id == block) / total if total > 0 else 0.0
            for block in sorted({c.group_id for c in by_id.values()})
        },
        evidence_confidence=_evidence_confidence(actions, inputs.beliefs),
        baselines=baselines,
        greedy_vs_exact_gap=gap,
        pending_verification=propose_tasks(
            frequency, inputs.voi_targets, inputs.verification_cost_inr, decision_id
        ),
        data_versions=list(inputs.data_versions),
        ledger_ref=LEDGER_PENDING,
        created_at=now or datetime.now(UTC),
    )


def ledger_payload(card: DecisionCard) -> dict[str, Any]:
    """What gets hashed. ledger_ref is left out because it exists only after the ledger has accepted the card."""
    return card.model_dump(mode="json", exclude={"ledger_ref"})


def with_ledger_ref(card: DecisionCard, seq: int) -> DecisionCard:
    return card.model_copy(update={"ledger_ref": f"ledger:{seq}"})


def classify(frequency: float) -> Classification:
    if frequency >= 0.80:
        return Classification.NO_REGRET
    return Classification.BET if frequency >= 0.20 else Classification.MARGINAL


def selection_frequency(
    objective: Objective, ids: Sequence[str], cost: Mapping[str, float], limits: Constraints
) -> dict[str, float]:
    """Share of scenarios in which each candidate would be chosen if that scenario were certain."""


    def solve(z: int) -> tuple[str, ...]:
        single = objective.for_scenario(z)
        if isinstance(single, CascadeObjective):
            return single.solve(cost, limits).items
        known = dict(zip(objective.candidate_ids, solo[:, z].tolist(), strict=True)) if single.submodular else None
        return constrained_greedy(ids, cost, single.gain, limits, solo_gain=known).items

    solo = objective.solo_gains()
    counts: Counter[str] = Counter()
    with ThreadPoolExecutor(_THREADS) as pool:  # each scenario has its own objective, so this is thread-safe
        for items in pool.map(solve, range(objective.n_scenarios)):
            counts.update(items)
    return {j: counts[j] / objective.n_scenarios for j in ids}


def _check(req: DecisionRequest, candidates: Sequence[Candidate], inputs: DecisionInputs) -> None:
    if req.problem not in _PROBLEMS:
        raise NotImplementedError(f"{req.problem} is not available yet")
    kind, needed = _PROBLEMS[req.problem]
    if any(c.kind != kind for c in candidates):
        raise ValueError(f"{req.problem} needs candidates of kind {kind}")
    expected_ids = sorted(c.candidate_id for c in candidates)
    if (inputs.exact_problem is None) != isinstance(inputs.objective, CascadeObjective):
        raise ValueError("exact_problem is needed for every problem except cascades")
    supplied: list[Objective | CoverageProblem] = [inputs.objective, *inputs.baseline_objectives.values()]
    if inputs.exact_problem is not None:
        supplied.append(inputs.exact_problem)
    if any(sorted(s.candidate_ids) != expected_ids for s in supplied):
        raise ValueError("candidates do not match the prepared scenarios")
    if any(sorted(score) != expected_ids for score in inputs.baseline_scores.values()):
        raise ValueError("every baseline score must cover exactly the candidates")
    if inputs.objective.n_scenarios != req.n_scenarios:
        raise ValueError(f"asked for {req.n_scenarios} scenarios, got {inputs.objective.n_scenarios}")
    missing = set(needed) - set(inputs.baseline_objectives) - set(inputs.baseline_scores)
    if missing:
        raise ValueError(f"missing baselines: {sorted(missing)}")


def _select(
    req: DecisionRequest,
    objective: Objective,
    ids: Sequence[str],
    cost: Mapping[str, float],
    limits: Constraints,
    block_of: Mapping[str, str],
) -> tuple[str, ...]:
    if req.min_benefit_share_per_block == 0:
        return _best_of_greedy_and_seeds(objective, ids, cost, limits)
    fair = greedy_with_min_share(
        ids,
        cost,
        objective.gain,
        limits,
        block_of,
        req.min_benefit_share_per_block,
        credit=lambda chosen, j: float(objective.scenario_gain(chosen, j).mean()),
    )
    if not fair.satisfied:
        lowest = min(fair.share_by_block.values())
        raise MinimumShareNotMet(
            f"no plan found with a share of {req.min_benefit_share_per_block:.0%} for every block; "
            f"the best one gives the worst-off block {lowest:.0%}"
        )
    return fair.selection.items


def _best_of_greedy_and_seeds(
    objective: Objective, ids: Sequence[str], cost: Mapping[str, float], limits: Constraints
) -> tuple[str, ...]:
    """Trying hundreds of starting pairs on all scenarios is too slow for a district. The pairs are tried on
    averaged inputs instead, and the result is used only if it really is better on the full scenarios."""
    if isinstance(objective, CascadeObjective):
        plans = [objective.solve(cost, limits)]
        if not plans[0].proven_optimal:
            greedy = constrained_greedy(ids, cost, objective.gain, limits)
            plans.append(ExactResult(greedy.items, greedy.value, float("inf"), False))
        return max(plans, key=lambda p: p.value).items
    averaged = objective.averaged()
    suggestion = greedy_with_seeds(
        ids, cost, averaged.gain, limits, shortlist=12, submodular=averaged.submodular
    ).items
    known = None
    if objective.submodular:
        means = objective.solo_gains().mean(axis=1).tolist()
        known = dict(zip(objective.candidate_ids, means, strict=True))
    options = [
        constrained_greedy(ids, cost, objective.gain, limits, solo_gain=known).items,
        best_single(ids, cost, (lambda _, j: known[j]) if known else objective.gain, limits).items,
        suggestion,
    ]
    scores = [risk_adjusted(objective.benefit_by_scenario(s), objective.rho) for s in options]
    return options[int(np.argmax(scores))]


def _actions(
    objective: Objective,
    selected: Sequence[str],
    by_id: Mapping[str, Candidate],
    frequency: Mapping[str, float],
) -> list[ActionResult]:
    shared = objective.shared_gains(selected) if isinstance(objective, CascadeObjective) else {}
    actions = []
    for i, j in enumerate(selected):
        added = shared[j] if j in shared else objective.scenario_gain(frozenset(selected[:i]), j)
        actions.append(
            ActionResult(
                candidate_id=j,
                label=by_id[j].label,
                cost_inr=by_id[j].cost_inr,
                group_id=by_id[j].group_id,
                expected_gain=float(added.mean()),
                p10_gain=p10(added),
                selection_frequency=frequency[j],
                classification=classify(frequency[j]),
            )
        )
    return actions


def _compare(
    req: DecisionRequest,
    inputs: DecisionInputs,
    ids: Sequence[str],
    cost: Mapping[str, float],
    limits: Constraints,
) -> tuple[list[BaselineResult], float | None]:
    objective = inputs.objective
    gap = None
    picks = {"largest_first": largest_first(objective, cost, limits)}
    if isinstance(objective, CascadeObjective):
        exact = objective.solve(cost, limits)
        picks["greedy"] = constrained_greedy(ids, cost, objective.gain, limits).items
        if exact.proven_optimal:
            gap = greedy_gap(risk_adjusted(objective.benefit_by_scenario(picks["greedy"]), objective.rho), exact)
    elif inputs.exact_problem is not None:
        exact = solve_exact(inputs.exact_problem, cost, limits, effort_limit=EXACT_EFFORT)
        if exact.proven_optimal:
            yes_no = CoverageObjective(inputs.exact_problem)
            gap = greedy_gap(greedy_with_seeds(ids, cost, yes_no.gain, limits, submodular=True).value, exact)
    for name, score in inputs.baseline_scores.items():
        picks[name] = take_in_order(highest_first(score), cost, limits)
    for name, other in inputs.baseline_objectives.items():
        picks[name] = constrained_greedy(ids, cost, other.gain, limits).items
    if exact.proven_optimal:
        picks["exact_ilp"] = exact.items

    results = {"random": random_baseline(objective, cost, limits, req.seed)}
    results.update({name: expected_benefit(objective, items) for name, items in picks.items()})
    return (
        [BaselineResult(name=name, expected_gain=value) for name, value in results.items()],
        gap,
    )


def _evidence_confidence(
    actions: Sequence[ActionResult], beliefs: Mapping[str, Sequence[BeliefState]]
) -> float:
    """Benefit-weighted average of 1 - (ci_high - ci_low)."""
    total = sum(a.expected_gain for a in actions)
    if total <= 0:
        return 0.0
    score = 0.0
    for a in actions:
        widths = [b.ci_high - b.ci_low for b in beliefs.get(a.candidate_id, ())]
        score += a.expected_gain * (1 - float(np.mean(widths)) if widths else 0.0)
    return min(1.0, max(0.0, score / total))
