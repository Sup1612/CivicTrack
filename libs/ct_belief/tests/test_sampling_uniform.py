import time
from datetime import UTC, datetime
from uuid import UUID, uuid4

import numpy as np
import pytest
from civictrack_contracts.enums import BeliefObjectKind
from civictrack_contracts.models import BeliefState
from ct_belief.audit import new_seed, sample, sample_fraction
from ct_belief.sampling import Sampler, draw
from scipy.stats import chisquare

NOW = datetime(2026, 12, 14, tzinfo=UTC)


def bs(p, n=2.0):
    return BeliefState(object_kind=BeliefObjectKind.ASSET, object_id=str(uuid4()), p_good=p, ci_low=max(p - .1, 0),
                       ci_high=min(p + .1, 1), n_effective_votes=n, updated_at=NOW)


@pytest.mark.m2
def test_sampling_is_uniform_chi2():  # M2-V15
    ids = [UUID(int=i + 1) for i in range(10)]
    counts = np.zeros(10)
    for seed in range(1000):
        for t in sample({"s": ids}, 3, seed):
            counts[int(t.int) - 1] += 1
    assert chisquare(counts).pvalue > 0.01


@pytest.mark.m2
def test_sampling_deterministic_strata_and_no_replacement():
    strata = {"b": [uuid4() for _ in range(12)], "a": [uuid4() for _ in range(2)], "c": []}
    s1, s2 = sample(strata, 5, 7), sample(strata, 5, 7)
    assert s1 == s2 and len(s1) == len(set(s1)) == 5 + 2
    assert sample(strata, 5, 7) != sample(strata, 5, 8)
    f = sample_fraction({"x": [uuid4() for _ in range(100)], "y": [uuid4() for _ in range(5)]}, 1)
    assert len(f) == 10 + 3          # 10% of 100, minimum 3 for the small stratum
    assert new_seed() != new_seed()


@pytest.mark.m2
def test_sampler_determinism_and_marginals():  # M2-V17
    beliefs = [bs(p, n) for p, n in [(0.05, 0), (0.3, 1), (0.5, 4), (0.8, 10), (0.97, 30)]]
    a = draw(beliefs, 2000, 11); b = draw(beliefs, 2000, 11)
    assert (a == b).all() and a.shape == (2000, 5) and a.dtype == bool
    assert np.abs(a.mean(axis=0) - np.array([b_.p_good for b_ in beliefs])).max() < 0.03
    assert not (draw(beliefs, 2000, 12) == a).all()
    assert Sampler().draw(beliefs, 5, 1).shape == (5, 5)
    assert draw([], 4, 1).shape == (4, 0)


@pytest.mark.m2
def test_sampler_correlation_groups_and_speed():
    beliefs = [bs(0.5, 5) for _ in range(6)]
    ind = draw(beliefs, 4000, 3); cor = draw(beliefs, 4000, 3, correlation_groups=[0, 0, 0, 1, 1, 1], rho=0.8)
    c_ind = np.corrcoef(ind[:, 0], ind[:, 1])[0, 1]; c_in = np.corrcoef(cor[:, 0], cor[:, 1])[0, 1]
    c_out = np.corrcoef(cor[:, 0], cor[:, 3])[0, 1]
    assert abs(c_ind) < 0.06 and c_in > 0.3 and abs(c_out) < 0.06
    assert abs(cor.mean() - 0.5) < 0.03
    big = [bs(0.7, 5) for _ in range(50_000)]
    t = time.time(); draw(big, 100, 1); assert time.time() - t < 2.0


@pytest.mark.m2
def test_bernoulli_select_equal_probability_and_verifiable():
    from ct_belief.audit import bernoulli_select
    from scipy.stats import binomtest
    ids = [uuid4() for _ in range(4000)]
    a = bernoulli_select(123, ids, 0.10); b = bernoulli_select(123, list(reversed(ids)), 0.10)
    assert a == b                                           # order-independent, reproducible from the ledgered seed
    assert binomtest(len(a), len(ids), 0.10).pvalue > 0.001
    assert set(bernoulli_select(124, ids, 0.10)) != set(a)
    assert bernoulli_select(1, ids, 0.0) == [] and len(bernoulli_select(1, ids, 1.0)) == len(ids)
