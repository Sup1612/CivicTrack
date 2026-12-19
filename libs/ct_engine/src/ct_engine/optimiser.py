"""OWNER: M3. Shared budgeted, equity-aware optimiser (spec: docs/members/MEMBER_3.md section 5)."""
from collections.abc import Callable, Sequence


def lazy_greedy(items: Sequence[str], cost: dict[str, float], gain: Callable[[frozenset[str], str], float],
                budget: float, k: int | None = None) -> list[str]:
    """Cost-benefit lazy greedy (priority queue of stale marginal gains). gain(S, j) = F(S+j)-F(S)."""
    raise NotImplementedError("M3")
