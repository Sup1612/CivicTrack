"""Property tests (Hypothesis) for the verification protocol. M2-V02..V07."""
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from civictrack_contracts.enums import VerificationAction, Vote
from civictrack_contracts.models import VerificationInput, VoteIn
from ct_belief.verification import evaluate, rank_solicitation, technician_p_claim
from hypothesis import given, settings
from hypothesis import strategies as st

NOW = datetime(2026, 12, 14, tzinfo=UTC)
rel = st.floats(min_value=0.02, max_value=0.98)


def mk(value, tpr=0.9, fpr=0.2, cluster=None, w=1.0, flags=()):
    return VoteIn(rater_id=uuid4(), value=value, tpr=tpr, fpr=fpr, cluster_key=cluster, integrity_weight=w, flags=list(flags), t=NOW)


def inp(votes, p_claim=0.7, unanswered=0):
    return VerificationInput(ticket_id=uuid4(), p_claim=p_claim, votes=votes, n_unanswered_solicitations=unanswered,
                             window_ends_at=NOW + timedelta(hours=72), now=NOW)


@pytest.mark.m2
@settings(max_examples=500, deadline=None)
@given(vals=st.lists(st.sampled_from([Vote.WORKS, Vote.BROKEN]), max_size=12), perm_seed=st.integers(0, 10_000))
def test_permutation_invariance(vals, perm_seed):
    import random
    votes = [mk(v, cluster=f"c{i}") for i, v in enumerate(vals)]
    shuffled = votes[:]; random.Random(perm_seed).shuffle(shuffled)
    a, b = evaluate(inp(votes)), evaluate(inp(shuffled))
    assert abs(a.log_odds - b.log_odds) < 1e-9 and a.action == b.action


@pytest.mark.m2
@settings(max_examples=500, deadline=None)
@given(vals=st.lists(st.sampled_from([Vote.WORKS, Vote.BROKEN]), max_size=8), tpr=rel, fpr=rel)
def test_monotone_in_votes(vals, tpr, fpr):
    if tpr <= fpr:
        tpr, fpr = max(tpr, fpr) + 0.0, min(tpr, fpr)
        if tpr == fpr:
            return
    base = [mk(v, tpr, fpr, cluster=f"c{i}") for i, v in enumerate(vals)]
    p0 = evaluate(inp(base)).p_good
    assert evaluate(inp(base + [mk(Vote.WORKS, tpr, fpr, cluster="new")])).p_good >= p0 - 1e-12
    assert evaluate(inp(base + [mk(Vote.BROKEN, tpr, fpr, cluster="new")])).p_good <= p0 + 1e-12


@pytest.mark.m2
@settings(max_examples=300, deadline=None)
@given(n=st.integers(1, 8), val=st.sampled_from([Vote.WORKS, Vote.BROKEN]))
def test_cluster_duplicates_do_not_change_L(n, val):
    one = evaluate(inp([mk(val, cluster="h1")]))
    many = evaluate(inp([mk(val, cluster="h1") for _ in range(n)]))
    assert abs(one.log_odds - many.log_odds) < 1e-9 and many.n_effective_votes == pytest.approx(1.0)


@pytest.mark.m2
@settings(max_examples=300, deadline=None)
@given(r=rel, vals=st.lists(st.sampled_from([Vote.WORKS, Vote.BROKEN]), min_size=1, max_size=10))
def test_tpr_equals_fpr_carries_no_information(r, vals):
    d0 = evaluate(inp([]))
    d1 = evaluate(inp([mk(v, r, r, cluster=f"c{i}") for i, v in enumerate(vals)]))
    assert abs(d0.log_odds - d1.log_odds) < 1e-9


@pytest.mark.m2
@settings(max_examples=300, deadline=None)
@given(n=st.integers(1, 200), p_claim=st.floats(0.001, 0.999))
def test_extreme_reliabilities_are_numerically_stable(n, p_claim):  # M2-V03
    votes = [mk(Vote.WORKS if i % 3 else Vote.BROKEN, 0.999, 0.001, cluster=f"c{i}") for i in range(n)]
    d = evaluate(inp(votes, p_claim))
    assert 0.0 < d.p_good < 1.0 and d.log_odds == d.log_odds and abs(d.log_odds) < 1e6


@pytest.mark.m2
def test_silence_never_closes_and_never_raises_belief():  # M2-V05
    d0 = evaluate(inp([], 0.7)); d5 = evaluate(inp([], 0.7, unanswered=5))
    assert d5.action == VerificationAction.REQUEST_MORE and d5.p_good <= d0.p_good <= 0.7 + 1e-9
    assert evaluate(inp([], 0.7, unanswered=50)).log_odds == pytest.approx(d5.log_odds)  # capped


@pytest.mark.m2
def test_single_reliable_vote_cannot_close():  # M2-V06
    d = evaluate(inp([mk(Vote.WORKS, 0.99, 0.01)], p_claim=0.95))
    assert d.p_good >= 0.95 and d.action == VerificationAction.REQUEST_MORE


@pytest.mark.m2
def test_flags_downweight():  # M2-V07
    base = evaluate(inp([mk(Vote.WORKS, cluster="a"), mk(Vote.WORKS, cluster="b")]))
    for flag in ("tech_linked", "reporter_linked"):
        flagged = evaluate(inp([mk(Vote.WORKS, cluster="a", flags=[flag]), mk(Vote.WORKS, cluster="b", flags=[flag])]))
        assert flagged.p_good < base.p_good and flagged.n_effective_votes < base.n_effective_votes
    low = evaluate(inp([mk(Vote.WORKS, cluster="a", w=0.1), mk(Vote.WORKS, cluster="b", w=0.1)]))
    assert low.p_good < base.p_good


@pytest.mark.m2
def test_one_broken_vote_requests_more_golden():
    d = evaluate(inp([mk(Vote.BROKEN)]))
    assert d.action == VerificationAction.REQUEST_MORE and abs(d.p_good - 0.226) < 0.002


@pytest.mark.m2
def test_technician_p_claim_shrinkage():
    assert technician_p_claim(0, 0) == pytest.approx(0.7)
    assert technician_p_claim(100, 100) > 0.95 and technician_p_claim(0, 100) < 0.1


@pytest.mark.m2
def test_rank_solicitation_prefers_reporter_and_independent_targets():
    t = uuid4(); rep, nv1, nv2 = uuid4(), uuid4(), uuid4()
    out = rank_solicitation(t, 0.6, [rep], [nv1, nv2], cluster_of={nv1: "seen", nv2: "new"}, seen_clusters={"seen"})
    assert out[0].rater_id == rep and len(out) == 3
    prios = {x.rater_id: x.priority for x in out}
    assert prios.get(nv2, 0) > prios.get(nv1, 0)
    assert rank_solicitation(t, 0.0, [rep], [], top_k=3)[0].priority == 0.0
