"""OWNER: M3. Shared budgeted optimiser core (spec: docs/members/MEMBER_3_SPATIAL_AND_DECISION_ENGINE.md section 6.A).

The caller supplies `gain(S, j) = F(S + j) - F(S)`, the extra benefit of adding candidate j to the set S.

Which guarantees hold:
- Lazy greedy returns exactly what naive greedy returns only when F is submodular (diminishing returns).
  Cascade repairs are NOT submodular, so there greedy is only a baseline.
- For a monotone submodular F under a budget alone, the better of greedy and the best single candidate
  reaches at least (1 - 1/e) / 2 of the optimum. `greedy_with_seeds` is never worse than either of them.
- With max_items, harm or spacing limits added, that bound is not guaranteed. Report the measured
  greedy-vs-exact gap instead of quoting it.

The minimum benefit share per block is not handled here: adding a candidate can repair a violated share, so
it cannot be checked one candidate at a time like the limits below.
"""

import heapq
import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import combinations

Gain = Callable[[frozenset[str], str], float]


@dataclass(frozen=True)
class Constraints:
    """Limits where a candidate that does not fit now can never fit later, so it can be dropped for good."""

    budget: float
    max_items: int | None = None
    harm: Mapping[str, float] = field(default_factory=dict)
    harm_cap: float | None = None
    positions_m: Mapping[str, tuple[float, float]] = field(default_factory=dict)
    """Metric (EPSG:32643) coordinates. Required for every candidate when min_spacing_m > 0."""
    min_spacing_m: float = 0.0

    def allows(self, selected: Sequence[str], candidate: str, cost: Mapping[str, float]) -> bool:
        """True if `candidate` can join the already feasible `selected` without breaking a limit."""
        if self.max_items is not None and len(selected) >= self.max_items:
            return False
        if sum(cost[s] for s in selected) + cost[candidate] > self.budget:
            return False
        if self.harm_cap is not None:
            if sum(self.harm.get(s, 0.0) for s in selected) + self.harm.get(candidate, 0.0) > self.harm_cap:
                return False
        if self.min_spacing_m > 0:
            here = self.positions_m[candidate]
            return all(math.dist(here, self.positions_m[s]) >= self.min_spacing_m for s in selected)
        return True


@dataclass(frozen=True)
class Selection:
    items: tuple[str, ...]
    """Chosen candidates in the order they were added."""
    value: float
    """F(items), counted from F(empty set) = 0."""


def _check_inputs(items: Sequence[str], cost: Mapping[str, float], constraints: Constraints) -> None:
    if not constraints.budget >= 0 or (constraints.harm_cap is not None and not constraints.harm_cap >= 0):
        raise ValueError("budget and harm_cap must be >= 0")
    if len(set(items)) != len(items):
        raise ValueError("candidate ids must be unique")
    for j in items:
        if not cost[j] >= 0:
            raise ValueError(f"cost of {j!r} must be >= 0, got {cost[j]}")
        if constraints.harm.get(j, 0.0) < 0:
            raise ValueError(f"harm of {j!r} must be >= 0")
        if constraints.min_spacing_m > 0 and j not in constraints.positions_m:
            raise ValueError(f"min_spacing_m is set but {j!r} has no position")


def _priority(gain: float, cost: float) -> tuple[float, float]:
    """Benefit per rupee, then raw benefit. Free candidates come first, ordered by raw benefit."""
    return (gain / cost if cost > 0 else math.inf, gain)


def _lazy_fill(
    items: Sequence[str],
    cost: Mapping[str, float],
    gain: Gain,
    constraints: Constraints,
    start: Sequence[str],
    solo_gain: Mapping[str, float] | None = None,
) -> Selection:
    """Grow `start` greedily. Old gains are upper bounds, so only the top of the queue needs refreshing.

    solo_gain: gains on the empty set, if known. Only for submodular F, where they are valid upper bounds.
    """
    selected: list[str] = []
    value = 0.0
    for j in start:
        value += gain(frozenset(selected), j)
        selected.append(j)

    # Entries: (-ratio, -gain, position in items, size of S when computed). Position makes ties deterministic.
    heap: list[tuple[float, float, int, int]] = []

    def push(index: int, g: float, computed_at: int) -> None:
        if g > 0:
            ratio, raw = _priority(g, cost[items[index]])
            heapq.heappush(heap, (-ratio, -raw, index, computed_at))

    for index, j in enumerate(items):
        if j in selected:
            continue
        if solo_gain is not None:  # limits are checked when the candidate reaches the top
            push(index, solo_gain[j], 0)
        elif constraints.allows(selected, j, cost):
            push(index, gain(frozenset(selected), j), len(selected))

    while heap:
        _, neg_gain, index, computed_at = heapq.heappop(heap)
        if not constraints.allows(selected, items[index], cost):
            continue
        if computed_at == len(selected):
            selected.append(items[index])
            value -= neg_gain
        else:
            push(index, gain(frozenset(selected), items[index]), len(selected))
    return Selection(tuple(selected), value)


def lazy_greedy(
    items: Sequence[str],
    cost: dict[str, float],
    gain: Callable[[frozenset[str], str], float],
    budget: float,
    k: int | None = None,
) -> list[str]:
    """Cost-benefit lazy greedy (priority queue of stale marginal gains). gain(S, j) = F(S+j)-F(S)."""
    return list(constrained_greedy(items, cost, gain, Constraints(budget=budget, max_items=k)).items)


def constrained_greedy(
    items: Sequence[str],
    cost: Mapping[str, float],
    gain: Gain,
    constraints: Constraints,
    start: Sequence[str] = (),
    solo_gain: Mapping[str, float] | None = None,
) -> Selection:
    """Lazy greedy that also respects the harm cap and minimum spacing. Candidates in `start` are always kept.

    solo_gain: known gain of every item on the empty set. Saves time, but is only valid if F is submodular.
    """
    _check_inputs(items, cost, constraints)
    if not all(constraints.allows(start[:i], j, cost) for i, j in enumerate(start)):
        raise ValueError("start breaks a limit")
    return _lazy_fill(items, cost, gain, constraints, start, solo_gain)


def naive_greedy(
    items: Sequence[str], cost: Mapping[str, float], gain: Gain, constraints: Constraints
) -> Selection:
    """Slow reference that recomputes every gain each round. Used to check the lazy version."""
    _check_inputs(items, cost, constraints)
    selected: list[str] = []
    value = 0.0
    while True:
        best: tuple[tuple[float, float], str] | None = None
        for j in items:
            if j in selected or not constraints.allows(selected, j, cost):
                continue
            g = gain(frozenset(selected), j)
            if g > 0 and (best is None or _priority(g, cost[j]) > best[0]):
                best = (_priority(g, cost[j]), j)
        if best is None:
            return Selection(tuple(selected), value)
        selected.append(best[1])
        value += best[0][1]


def best_single(
    items: Sequence[str], cost: Mapping[str, float], gain: Gain, constraints: Constraints
) -> Selection:
    """The most valuable single candidate that fits, or an empty selection."""
    _check_inputs(items, cost, constraints)
    best = Selection((), 0.0)
    for j in items:
        if constraints.allows((), j, cost):
            g = gain(frozenset(), j)
            if g > best.value:
                best = Selection((j,), g)
    return best


def greedy_with_seeds(
    items: Sequence[str],
    cost: Mapping[str, float],
    gain: Gain,
    constraints: Constraints,
    seed_size: int = 2,
    shortlist: int | None = 20,
    submodular: bool = False,
) -> Selection:
    """Best of: plain greedy, the best single candidate, and greedy restarted from small seed sets.

    Seeds are all feasible sets of up to `seed_size` candidates taken from the `shortlist` candidates with the
    highest individual gain (None = all). The shortlist matters: 300 candidates have 44 850 pairs.
    submodular=True skips most of the recalculation between seeds. Set it only if F really is submodular.
    """
    if not 0 <= seed_size <= 2:
        raise ValueError("seed_size must be 0, 1 or 2")
    if shortlist is not None and shortlist < 0:
        raise ValueError("shortlist must be >= 0")
    _check_inputs(items, cost, constraints)
    solo_gain = {j: gain(frozenset(), j) for j in items}
    known = solo_gain if submodular else None
    best = _lazy_fill(items, cost, gain, constraints, (), known)
    fits = {j: g for j, g in solo_gain.items() if constraints.allows((), j, cost)}
    for j, g in fits.items():
        if g > best.value:
            best = Selection((j,), g)

    pool = sorted(fits, key=lambda j: -fits[j])[:shortlist]
    for size in range(1, seed_size + 1):
        for seed in combinations(pool, size):
            if all(constraints.allows(seed[:i], j, cost) for i, j in enumerate(seed)):
                found = _lazy_fill(items, cost, gain, constraints, seed, known)
                if found.value > best.value:
                    best = found
    return best
