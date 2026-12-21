"""OWNER: M3. Fairness between blocks (spec 6.A, "Equity" row).

Two separate tools:
- lambda raises the demand weight of deprived cells. Sweeping it gives the efficiency-equity frontier.
- A minimum benefit share per block forces some benefit into every block.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
from numpy.typing import NDArray

from ct_engine.optimiser import Constraints, Gain, Selection, constrained_greedy

Floats = NDArray[np.floating[Any]]
LAMBDAS = (0.0, 0.5, 1.0, 2.0)


def demand_weight(
    population: Floats, deprivation: Floats, criticality: Floats, equity_lambda: float
) -> Floats:
    """w_g = pop_g * (1 + lambda * deprivation_g) + criticality_g."""
    return population * (1 + equity_lambda * deprivation) + criticality


@dataclass(frozen=True)
class FrontierPoint:
    equity_lambda: float
    items: tuple[str, ...]
    efficiency: float
    """Benefit with no equity weighting (lambda = 0)."""
    deprived_benefit: float
    """Benefit weighted by deprivation, the part that lambda multiplies."""


def equity_frontier(
    solve: Callable[[float], Sequence[str]],
    efficiency: Callable[[Sequence[str]], float],
    deprived_benefit: Callable[[Sequence[str]], float],
    lambdas: Sequence[float] = LAMBDAS,
) -> list[FrontierPoint]:
    """Solve once per lambda, then give each lambda the best of ALL selections found.

    The objective is efficiency + lambda * deprived_benefit. Choosing from one shared pool guarantees a clean
    trade-off: as lambda rises, deprived_benefit never falls and efficiency never rises. Separate greedy runs
    alone would not guarantee that.
    """
    ordered = sorted(lambdas)
    if ordered and ordered[0] < 0:
        raise ValueError("lambda must be >= 0")
    pool = list(dict.fromkeys(tuple(solve(lam)) for lam in ordered))
    scores = [(efficiency(items), deprived_benefit(items)) for items in pool]
    points = []
    for lam in ordered:
        best = max(range(len(pool)), key=lambda i: scores[i][0] + lam * scores[i][1])
        points.append(FrontierPoint(lam, pool[best], *scores[best]))
    return points


def benefit_share_by_block(
    selected: Sequence[str], gain: Gain, block_of: Mapping[str, str]
) -> dict[str, float]:
    """Share of total benefit credited to each block, using the candidate's own block (Candidate.group_id).

    Each candidate is credited with what it added when it was chosen, so shares add up to 1 but depend on the
    order of `selected`. A tower that also serves a neighbouring block is credited only to its own block.
    """
    credit = {block: 0.0 for block in sorted(set(block_of.values()))}
    for i, j in enumerate(selected):
        credit[block_of[j]] += gain(frozenset(selected[:i]), j)
    total = sum(credit.values())
    return {block: value / total if total > 0 else 0.0 for block, value in credit.items()}


@dataclass(frozen=True)
class FairSelection:
    selection: Selection
    share_by_block: dict[str, float]
    satisfied: bool
    """False means no selection meeting the minimum was FOUND. It does not prove that none exists."""


def greedy_with_min_share(
    items: Sequence[str],
    cost: Mapping[str, float],
    gain: Gain,
    constraints: Constraints,
    block_of: Mapping[str, str],
    min_share: float,
    credit: Gain | None = None,
) -> FairSelection:
    """Greedy, then repeatedly reserve the best-value candidate of the worst-off block until all blocks pass.

    Every block with at least one candidate in `items` must reach `min_share`. The method never drops a useful
    candidate from a well-served block just to make the percentages look better. `credit` is the gain used for
    measuring shares when it differs from the gain being optimised (for example expected vs risk-adjusted).
    """
    if not 0 <= min_share <= 1:
        raise ValueError("min_share must be in [0, 1]")
    blocks = {j: block_of[j] for j in items}
    if min_share * len(set(blocks.values())) > 1 + 1e-9:
        raise ValueError(f"{len(set(blocks.values()))} blocks cannot each receive a share of {min_share}")

    reserved: list[str] = []
    best: FairSelection | None = None
    while True:
        found = constrained_greedy(items, cost, gain, constraints, start=reserved)
        share = benefit_share_by_block(found.items, credit or gain, blocks)
        worst = min(share, key=share.__getitem__, default=None)
        satisfied = worst is None or share[worst] >= min_share - 1e-12
        result = FairSelection(found, share, satisfied)
        if satisfied:
            return result
        if best is None or min(share.values()) > min(best.share_by_block.values()):
            best = result
        options = [j for j in items if blocks[j] == worst and j not in reserved]
        extra = constrained_greedy(
            reserved + options, cost, gain, constraints, start=reserved
        ).items[len(reserved) :]
        if not extra:
            return best
        reserved.append(extra[0])
