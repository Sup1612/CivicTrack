"""M3-V27: a tower decision at district size, 200 000 cells x 300 candidates x 100 scenarios.

Run: uv run pytest tests/perf -s    (needs about 3 GB of free memory)
Skipped on CI, where shared machines make wall-clock limits unreliable."""

import os
import time

import numpy as np
import pytest
from civictrack_contracts.models import Candidate, DecisionRequest
from ct_engine.coverage_plugin import CoverageObjective, build_coverage_problem, threshold_problem
from ct_engine.decision_card import DecisionInputs, build_card

ROWS, COLS, N_CANDIDATES, N_SCENARIOS = 400, 500, 300, 100
N_VILLAGES = 400


@pytest.mark.m3
@pytest.mark.skipif("CI" in os.environ, reason="wall-clock limits are unreliable on shared CI machines")
def test_cold_run_within_60_s_and_rerun_within_5_s():
    rng = np.random.default_rng(0)
    raw, villages, positions, candidates = {}, {}, {}, []
    row, col = np.divmod(np.arange(ROWS * COLS), COLS)
    village_cells = rng.choice(ROWS * COLS, N_VILLAGES, replace=False)
    for i in range(N_CANDIDATES):
        j, y, x = f"site-{i:03}", rng.integers(ROWS), rng.integers(COLS)
        strength = 1 - np.hypot(row - y, col - x) / 50  # reaches 5 km
        cells = np.flatnonzero(strength > 0)
        noise = 0.7 + 0.6 * rng.random((1, N_SCENARIOS), dtype=np.float32)
        raw[j] = (cells, np.clip(strength[cells, None].astype(np.float32) * noise, 0, 1))
        near = np.flatnonzero(strength[village_cells] > 0)
        villages[j] = (near, np.clip(strength[village_cells[near], None], 0, 1))
        positions[j] = (x * 100.0, y * 100.0)
        fields = dict(candidate_id=j, kind="tower_site", group_id=f"block-{i % 4}", label=j)
        candidates.append(Candidate(cost_inr=int(rng.integers(5, 15)) * 1_000_000, **fields))
    people = rng.lognormal(size=(ROWS * COLS, 1)).astype(np.float32) * np.ones((1, N_SCENARIOS), np.float32)

    started = time.perf_counter()
    problem = build_coverage_problem(raw, people, np.zeros_like(people), np.float32)
    ones = np.ones((N_VILLAGES, 1))
    inputs = DecisionInputs(
        objective=CoverageObjective(problem),
        exact_problem=threshold_problem(problem),
        data_versions=[],
        baseline_objectives={"village_count": CoverageObjective(build_coverage_problem(villages, ones, 0 * ones))},
        positions_m=positions,
        min_spacing_m=1000,
    )
    request = dict(module="reach", problem="tower_siting", district_id="made-up", n_scenarios=N_SCENARIOS)
    build_card(DecisionRequest(budget_inr=150_000_000, **request), candidates, inputs)
    cold = time.perf_counter() - started

    reruns = []
    for budget in (120_000_000, 200_000_000):
        started = time.perf_counter()
        assert build_card(DecisionRequest(budget_inr=budget, **request), candidates, inputs).actions
        reruns.append(time.perf_counter() - started)
    print(f"\ncold {cold:.1f} s, reruns {', '.join(f'{r:.1f} s' for r in reruns)}")
    assert cold <= 60
    assert max(reruns) <= 5
