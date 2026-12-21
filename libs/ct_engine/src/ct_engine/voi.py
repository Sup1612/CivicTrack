"""OWNER: M3. Value-of-information proxy: rank = selection-frequency uncertainty / verification cost.
uncertainty = 4*f*(1-f) with f = selection frequency (1.0 at f=0.5).

A candidate chosen in half of the scenarios is the one where a field check is most likely to change the plan.
Closure audits are never proposed here: they must stay uniformly random (M2), or the audit certificate is biased.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from uuid import NAMESPACE_URL, UUID, uuid5

from civictrack_contracts.enums import BeliefObjectKind, TaskKind
from civictrack_contracts.models import DecisionCard, GeoPoint, VerificationTask

MAX_TASKS = 20


@dataclass(frozen=True)
class VoiTarget:
    """The thing to check in the field for one candidate: a cell, a flow edge or an asset."""

    kind: TaskKind
    target_kind: BeliefObjectKind
    target_id: str
    geom: GeoPoint | None = None

    def __post_init__(self) -> None:
        if self.kind == TaskKind.CLOSURE_AUDIT:
            raise ValueError("closure audits belong to M2's random sampler")


def uncertainty(frequency: float) -> float:
    return 4 * frequency * (1 - frequency)


def propose_tasks(
    frequency: Mapping[str, float],
    targets: Mapping[str, VoiTarget],
    unit_cost_inr: Mapping[str, int],
    decision_id: UUID,
    max_tasks: int = MAX_TASKS,
) -> list[VerificationTask]:
    """Most valuable checks first. Candidates sharing a target produce one task, with the highest value.

    unit_cost_inr: task kind -> cost of one check. Task ids are derived from the decision and target, so proposing
    the same tasks again does not create duplicates.
    """
    tasks: dict[tuple[TaskKind, str], VerificationTask] = {}
    for candidate_id, target in targets.items():
        value = uncertainty(frequency[candidate_id])
        if value <= 0:
            continue
        cost = unit_cost_inr[target.kind]
        if cost <= 0:
            raise ValueError(f"verification cost of {target.kind} must be > 0")
        key = (target.kind, target.target_id)
        if key in tasks and tasks[key].value_score >= value / cost:
            continue
        tasks[key] = VerificationTask(
            task_id=uuid5(NAMESPACE_URL, f"{decision_id}|{target.kind}|{target.target_id}"),
            kind=target.kind,
            target_kind=target.target_kind,
            target_id=target.target_id,
            geom=target.geom,
            value_score=value / cost,
            cost_est_inr=cost,
            created_by_decision_id=decision_id,
        )
    return sorted(tasks.values(), key=lambda t: (-t.value_score, t.kind, t.target_id))[:max_tasks]


class CardVoiRanker:
    """Implements the VoiRanker protocol for an existing card.

    A card lists only the chosen candidates, so near misses are visible only if `frequency` is supplied too.
    """

    def __init__(self, targets: Mapping[str, VoiTarget], frequency: Mapping[str, float] | None = None) -> None:
        self._targets = targets
        self._frequency = frequency

    def rank_tasks(self, card: DecisionCard, unit_cost_inr: dict[str, int]) -> list[VerificationTask]:
        known = {a.candidate_id: a.selection_frequency for a in card.actions} | dict(self._frequency or {})
        targets = {j: t for j, t in self._targets.items() if j in known}
        return propose_tasks(known, targets, unit_cost_inr, card.decision_id)
