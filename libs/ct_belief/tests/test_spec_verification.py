"""EXECUTABLE SPEC (M2). Remove xfail markers as you implement. Numbers verified by hand:
 ln(0.7/0.3)=0.8473 ; works vote: ln(0.9/0.2)=1.5041 ; broken vote: ln(0.1/0.8)=-2.0794"""
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from civictrack_contracts.enums import VerificationAction, Vote
from civictrack_contracts.models import VerificationInput, VoteIn

from ct_belief.verification import evaluate

NOW = datetime(2026, 12, 14, tzinfo=timezone.utc)


def _inp(values):
    votes = [VoteIn(rater_id=uuid4(), value=v, tpr=0.9, fpr=0.2, cluster_key=f"c{i}", t=NOW) for i, v in enumerate(values)]
    return VerificationInput(ticket_id=uuid4(), p_claim=0.7, votes=votes, window_ends_at=NOW + timedelta(hours=72), now=NOW)


@pytest.mark.m2
@pytest.mark.xfail(raises=NotImplementedError, strict=False)
def test_two_independent_works_votes_close():
    d = evaluate(_inp([Vote.WORKS, Vote.WORKS]))
    assert d.action == VerificationAction.CLOSE_VERIFIED and abs(d.p_good - 0.979) < 0.002


@pytest.mark.m2
@pytest.mark.xfail(raises=NotImplementedError, strict=False)
def test_two_broken_votes_reopen():
    d = evaluate(_inp([Vote.BROKEN, Vote.BROKEN]))
    assert d.action == VerificationAction.REOPEN_ESCALATE and abs(d.p_good - 0.0352) < 0.002


@pytest.mark.m2
@pytest.mark.xfail(raises=NotImplementedError, strict=False)
def test_no_votes_never_closes():  # silence is not consent
    assert evaluate(_inp([])).action == VerificationAction.REQUEST_MORE


@pytest.mark.m2
@pytest.mark.xfail(raises=NotImplementedError, strict=False)
def test_same_cluster_votes_count_once():
    inp = _inp([Vote.WORKS, Vote.WORKS])
    for v in inp.votes:
        v.cluster_key = "same-household"
    assert evaluate(inp).n_effective_votes == pytest.approx(1.0)
