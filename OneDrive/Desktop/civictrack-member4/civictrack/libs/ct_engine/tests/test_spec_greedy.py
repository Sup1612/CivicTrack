import pytest
from ct_engine.optimiser import lazy_greedy

SETS = {"A": {1, 2, 3}, "B": {3, 4}, "C": {5, 6, 7, 8}}


def _gain(S, j):
    covered = set().union(*(SETS[s] for s in S)) if S else set()
    return len(SETS[j] - covered)


@pytest.mark.m3
@pytest.mark.xfail(raises=NotImplementedError, strict=False)
def test_lazy_greedy_picks_c_then_a():
    assert lazy_greedy(list(SETS), {k: 1 for k in SETS}, _gain, budget=2) == ["C", "A"]
