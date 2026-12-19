"""OWNER: M3. Simple methods the Decision Card is compared with. All obey the same limits, except that the minimum
benefit share per block applies only to the recommended plan."""

from collections.abc import Iterable, Mapping, Sequence

import numpy as np

from ct_engine.optimiser import Constraints
from ct_engine.scenarios import Objective, generator

RANDOM_REPEATS = 20


def take_in_order(order: Iterable[str], cost: Mapping[str, float], limits: Constraints) -> tuple[str, ...]:
    """Go down the list and take everything that still fits."""
    taken: list[str] = []
    for j in order:
        if limits.allows(taken, j, cost):
            taken.append(j)
    return tuple(taken)


def highest_first(score: Mapping[str, float]) -> list[str]:
    """Candidates by falling score. Equal scores are ordered by id so results repeat."""
    return sorted(score, key=lambda j: (-score[j], j))


def expected_benefit(objective: Objective, selected: Sequence[str]) -> float:
    return float(objective.benefit_by_scenario(selected).mean())


def random_baseline(objective: Objective, cost: Mapping[str, float], limits: Constraints, seed: int) -> float:
    """Average over several random orders, so one lucky or unlucky draw does not decide the comparison."""
    ids = sorted(objective.candidate_ids)
    rng = generator(seed, "random_baseline")
    picks = [take_in_order(rng.permutation(ids).tolist(), cost, limits) for _ in range(RANDOM_REPEATS)]
    return float(np.mean([expected_benefit(objective, s) for s in picks]))


def largest_first(objective: Objective, cost: Mapping[str, float], limits: Constraints) -> tuple[str, ...]:
    """Biggest benefit on its own first, ignoring both cost and overlap with earlier choices."""
    empty: frozenset[str] = frozenset()
    solo = {j: float(objective.scenario_gain(empty, j).mean()) for j in objective.candidate_ids}
    return take_in_order(highest_first(solo), cost, limits)
