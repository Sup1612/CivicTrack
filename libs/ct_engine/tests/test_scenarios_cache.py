"""Scenario randomness, risk summaries and the scenario cache (library part of M3-V06)."""

import subprocess
import sys
from datetime import UTC, datetime

import numpy as np
import pytest
from civictrack_contracts.enums import BeliefObjectKind
from civictrack_contracts.models import BeliefState
from ct_engine.cache import ScenarioCache, content_key
from ct_engine.scenarios import (
    belief_draws,
    cvar_loss,
    demand_multipliers,
    derived_seed,
    generator,
    p10,
    risk_adjusted,
)

pytestmark = pytest.mark.m3


def test_same_seed_repeats_and_other_seeds_differ():
    first = demand_multipliers(42, 50, 20)
    assert np.array_equal(first, demand_multipliers(42, 50, 20))
    assert not np.array_equal(first, demand_multipliers(43, 50, 20))
    assert not np.array_equal(generator(42, "demand").random(5), generator(42, "belief").random(5))
    generator(-1, "demand")  # the request contract allows negative seeds


def test_seed_is_stable_across_python_processes():
    """Python randomises hash() per process, so this would catch using it by accident."""
    code = "from ct_engine.scenarios import derived_seed; print(derived_seed(42, 'demand'))"
    fresh = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert int(fresh.stdout) == derived_seed(42, "demand")


def test_demand_multipliers_average_one_with_ten_percent_spread():
    draws = demand_multipliers(42, 1000, 200)
    assert draws.shape == (1000, 200) and (draws > 0).all()
    assert draws.mean() == pytest.approx(1, abs=0.002)
    assert draws.std() == pytest.approx(0.10, abs=0.005)


def test_risk_summaries_on_known_numbers():
    benefit = np.arange(1.0, 21.0)  # 1..20; the worst 10% are the two values 1 and 2
    assert cvar_loss(benefit) == -1.5
    assert p10(benefit) == pytest.approx(2.9)
    assert risk_adjusted(benefit) == 10.5
    assert risk_adjusted(benefit, rho=0.5) == 10.5 + 0.5 * 1.5
    assert cvar_loss(np.array([3.0]), tail=0.01) == -3
    with pytest.raises(ValueError):
        cvar_loss(benefit, tail=0)


class SamplerDouble:
    """Test double only. M2 owns the real BeliefSampler, which is not implemented yet."""

    def __init__(self, transform=lambda drawn: drawn):
        self.transform = transform

    def draw(self, beliefs, n, seed):
        p = np.array([b.p_good for b in beliefs])
        return self.transform(np.random.default_rng(seed).random((n, len(beliefs))) < p)


def _belief(p_good):
    return BeliefState(
        object_kind=BeliefObjectKind.CELL,
        object_id="r1c1",
        p_good=p_good,
        ci_low=0,
        ci_high=1,
        n_effective_votes=1,
        updated_at=datetime(2026, 12, 19, tzinfo=UTC),
    )


def test_belief_draws_repeat_and_bad_samplers_are_rejected():
    beliefs = [_belief(0.0), _belief(0.5), _belief(1.0)]
    drawn = belief_draws(SamplerDouble(), beliefs, 200, seed=42)
    assert np.array_equal(drawn, belief_draws(SamplerDouble(), beliefs, 200, seed=42))
    assert not drawn[:, 0].any() and drawn[:, 2].all() and 0 < drawn[:, 1].mean() < 1
    for broken in (np.transpose, lambda drawn: drawn.astype(float)):
        with pytest.raises(ValueError, match="BeliefSampler"):
            belief_draws(SamplerDouble(broken), beliefs, 200, seed=42)


def test_content_key_notices_every_change():
    demand = np.arange(6.0)
    base = content_key(demand=demand, seed=42)
    assert base == content_key(seed=42, demand=demand.copy())
    changed = [
        content_key(demand=demand + 1e-12, seed=42),
        content_key(demand=demand.reshape(2, 3), seed=42),
        content_key(demand=demand.astype(np.float32), seed=42),
        content_key(demand=demand, seed=43),
        content_key(demand=demand, seed="42"),
        content_key(other=demand, seed=42),
    ]
    assert len({base, *changed}) == 7


def test_cache_builds_once_and_evicts_the_oldest():
    built = []

    def get(key):
        return cache.get_or_build(key, lambda: built.append(key) or key.upper())

    cache = ScenarioCache(max_entries=2)
    assert [get(k) for k in "aabacb"] == list("AABACB")
    assert built == ["a", "b", "c", "b"]  # c evicted b, because a had been used more recently
    with pytest.raises(ValueError):
        ScenarioCache(max_entries=0)
