import numpy as np
import pytest
from ct_belief.dawid_skene import fit, uninformative


def simulate(seed, n_raters=150, n_tickets=2500, votes_per=5, adversarial=0.0, p_working=0.7):
    rng = np.random.default_rng(seed)
    tpr = rng.beta(8, 2, n_raters); fpr = rng.beta(2, 8, n_raters)
    adv = rng.random(n_raters) < adversarial
    truth = (rng.random(n_tickets) < p_working).astype(int)
    rows = []
    for t in range(n_tickets):
        for r in rng.choice(n_raters, votes_per, replace=False):
            if adv[r]:
                v = 1  # always says works
            else:
                v = int(rng.random() < (tpr[r] if truth[t] else fpr[r]))
            rows.append((f"t{t}", f"r{r}", v))
    return rows, tpr, fpr, truth, adv


def _rmse(est, tpr, fpr, n=150):
    a = np.array([est[f"r{i}"][0] for i in range(n)]); b = np.array([est[f"r{i}"][1] for i in range(n)])
    return float(np.sqrt(np.mean((a - tpr) ** 2))), float(np.sqrt(np.mean((b - fpr) ** 2)))


@pytest.mark.m2
def test_recovers_reliability_rmse():  # M2-V09
    """~200 votes per rater (30 000 votes). With ~80 votes/rater even an ORACLE that knows every true label has
    fpr RMSE ~0.06 (only ~25 votes land on broken tickets), so the achievable target depends on vote density."""
    rows, tpr, fpr, truth, adv = simulate(1, n_tickets=6000)
    assert len(rows) >= 30000
    est = fit(rows)
    e_t, e_f = _rmse(est, tpr, fpr)
    assert e_t < 0.05 and e_f < 0.05
    oracle = fit(rows, clamped={f"t{i}": int(truth[i]) for i in range(len(truth))})
    o_t, o_f = _rmse(oracle, tpr, fpr)
    assert e_t <= 1.2 * o_t and e_f <= 1.2 * o_f          # near-optimal vs. the oracle estimator


@pytest.mark.m2
def test_audit_clamps_never_hurt_and_sparse_regime_near_oracle():
    rows, tpr, fpr, truth, adv = simulate(2)             # sparse regime: 12 500 votes
    plain = _rmse(fit(rows), tpr, fpr)
    rng = np.random.default_rng(5)
    audited = rng.choice(len(truth), size=len(truth) // 5, replace=False)
    clamped = _rmse(fit(rows, clamped={f"t{i}": int(truth[i]) for i in audited}), tpr, fpr)
    assert clamped[0] <= plain[0] + 1e-3 and clamped[1] <= plain[1] + 1e-3
    oracle = _rmse(fit(rows, clamped={f"t{i}": int(truth[i]) for i in range(len(truth))}), tpr, fpr)
    assert plain[0] <= 1.25 * oracle[0] and plain[1] <= 1.25 * oracle[1]


@pytest.mark.m2
def test_label_switching_guard_with_adversaries():  # M2-V10
    rows, tpr, fpr, truth, adv = simulate(3, adversarial=0.30, n_tickets=4000)
    est = fit(rows)
    assert all(t > f for t, f in est.values())                                   # constraint holds for everyone
    good = [i for i in range(150) if not adv[i]]
    assert np.mean([est[f"r{i}"][0] > est[f"r{i}"][1] + 0.3 for i in good]) > 0.9   # honest raters not flipped
    flagged = uninformative(est, {f"r{i}": 100 for i in range(150)})
    assert sum(adv[int(r[1:])] for r in flagged) >= 0.9 * adv.sum()              # always-works raters detected
    assert sum(not adv[int(r[1:])] for r in flagged) <= 0.05 * len(good)         # few honest raters flagged
    assert uninformative(est, {f"r{i}": 5 for i in range(150)}) == set()         # too few votes => never flagged


@pytest.mark.m2
def test_sparse_raters_stay_near_prior_and_empty_ok():
    assert fit([]) == {}
    est = fit([("t1", "solo", 1)], prior_tpr=0.8, prior_fpr=0.25)
    assert abs(est["solo"][0] - 0.8) < 0.1 and abs(est["solo"][1] - 0.25) < 0.1
