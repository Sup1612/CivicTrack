from datetime import UTC, datetime, timedelta
from uuid import uuid4

import numpy as np
import pytest
from civictrack_contracts.enums import AuditKind, AuditPopulation
from civictrack_contracts.models import AuditOutcome
from ct_belief.audit import (
    AuditServiceImpl,
    bound_sequence,
    bound_sequence_batch,
    certificate,
    clopper_pearson_upper,
    upper_bound,
)

T0 = datetime(2026, 12, 1, tzinfo=UTC)


def out(i, broken, kind=AuditKind.RANDOM, pop=AuditPopulation.VERIFIED_CLOSURES):
    return AuditOutcome(audit_id=uuid4(), ticket_id=uuid4(), stratum="p1", audit_kind=kind, population=pop,
                        sampled_at=T0, audited_at=T0 + timedelta(hours=i), still_broken=broken)


@pytest.mark.m2
@pytest.mark.parametrize("mu,runs", [(0.01, 1000), (0.05, 1000), (0.20, 1000)])
def test_anytime_coverage(mu, runs):  # M2-V11 (CI size; full 10 000-run version: scripts/audit_coverage_full.py)
    rng = np.random.default_rng(int(mu * 1000))
    x = (rng.random((runs, 300)) < mu).astype(float)
    ub = bound_sequence_batch(x)
    violated = (ub < mu).any(axis=1).mean()          # bound fell below the true rate at ANY stopping time
    assert violated <= 0.05, f"violation rate {violated}"


@pytest.mark.m2
def test_batch_equals_single():
    rng = np.random.default_rng(0)
    x = (rng.random((4, 60)) < 0.1).astype(float)
    b = bound_sequence_batch(x)
    for i in range(4):
        assert np.allclose(b[i], bound_sequence(x[i].tolist()))


@pytest.mark.m2
def test_monotone_tightening_and_edge_cases():  # M2-V12
    rng = np.random.default_rng(3)
    xs = (rng.random(150) < 0.05).astype(float).tolist()
    seq = bound_sequence(xs)
    assert all(seq[i + 1] <= seq[i] + 1e-12 for i in range(len(seq) - 1))
    assert upper_bound(0, 0) == 1.0
    assert upper_bound(30, 30) >= 0.99
    nf = [upper_bound(n, 0) for n in (10, 40, 160, 640)]
    assert all(nf[i + 1] < nf[i] for i in range(3)) and nf[-1] < 0.05
    assert upper_bound(84, 5) > upper_bound(84, 2) > upper_bound(84, 0)
    with pytest.raises(ValueError):
        upper_bound(5, 6)


@pytest.mark.m2
def test_reference_numbers_for_readme():  # M2-V16
    cp = clopper_pearson_upper(84, 2); bc = upper_bound(84, 2)
    assert abs(cp - 0.073) < 0.005 and abs(bc - 0.099) < 0.005 and bc > cp   # valid-anytime bound is wider


@pytest.mark.m2
def test_only_random_audits_count():  # M2-V13
    rand = [out(i, i < 2) for i in range(20)]
    targeted = [out(100 + i, True, kind=AuditKind.TARGETED) for i in range(20)]
    c_all = certificate(rand + targeted, "block:b1")
    c_rand = certificate(rand, "block:b1")
    assert c_all.n_audits == 20 and c_all.n_false_closures == 2 and c_all.upper_bound == c_rand.upper_bound
    pending = out(500, None)
    assert certificate(rand + [pending], "block:b1").n_audits == 20


@pytest.mark.m2
def test_population_filter_and_chronological_order():
    v = [out(i, False, pop=AuditPopulation.VERIFIED_CLOSURES) for i in range(10)]
    u = [out(20 + i, True, pop=AuditPopulation.UNVERIFIED_CLOSURES) for i in range(10)]
    assert certificate(v + u, "d", AuditPopulation.VERIFIED_CLOSURES).n_false_closures == 0
    assert certificate(v + u, "d", AuditPopulation.UNVERIFIED_CLOSURES).n_false_closures == 10
    assert certificate(v + u, "d", AuditPopulation.ALL_CLOSURES).n_audits == 20
    assert certificate([], "d").upper_bound == 1.0
    assert AuditServiceImpl().certificate(v, "d").method == "betting_cs"
