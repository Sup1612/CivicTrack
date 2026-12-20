from datetime import UTC, datetime, timedelta
from uuid import uuid4

import numpy as np
import pandas as pd
import pytest
from civictrack_contracts.enums import BeliefObjectKind, EvidenceKind, Vote
from civictrack_contracts.models import SignalSampleIn, VoteIn
from ct_belief.belief import decay_prior, material_change, update_belief
from ct_belief.evidence_map import evidence_to_vote, sample_to_vote
from ct_belief.reliability import FEATURES, asset_stats, build_spells, fit_failure_model, recurring_failure
from ct_belief.scoring import delay_cause_mix, technician_scores

NOW = datetime(2026, 12, 14, tzinfo=UTC)


def rows(tech, n, rate, block="b1", parts=0.0, seed=0):
    rng = np.random.default_rng(seed)
    y = (rng.random(n) < rate).astype(int)
    return pd.DataFrame(dict(technician_id=tech, block_id=block, first_time_fix=y, reopened=1 - y, sla_met=1,
                             fault_code=rng.choice(["PUMP_FAILURE", "POWER_FAILURE"], n), parts_wait_h=parts,
                             distance_m=rng.uniform(500, 4000, n), severity=rng.integers(2, 5, n)))


@pytest.mark.m2
def test_parts_delay_not_blamed_on_technician():  # M2-V21
    base = [rows(f"t{i}", 40, 0.8, seed=i) for i in range(5)]
    a = rows("A", 30, 0.8, seed=100)
    b = a.assign(technician_id="B", parts_wait_h=18.0)      # identical outcomes, but with coded 18h parts delays
    df = pd.concat(base + [a, b], ignore_index=True)
    s = technician_scores(df).set_index("technician_id")["score"]
    assert abs(s["A"] - s["B"]) < 0.02


@pytest.mark.m2
def test_shrinkage_for_small_samples():  # M2-V22
    base = [rows(f"t{i}", 60, 0.8, seed=i) for i in range(6)]
    tiny = rows("tiny", 2, 0.0, seed=9)                     # 2 tickets, BOTH failures (worst case)
    ok = rows("ok2", 2, 0.5, seed=11); ok = ok.assign(first_time_fix=[1, 0], reopened=[0, 1])   # typical: 1 of 2
    df = pd.concat(base + [tiny, ok], ignore_index=True)
    s = technician_scores(df).set_index("technician_id")["score"]
    block_mean = s.drop(["tiny", "ok2"]).mean()
    assert abs(s["ok2"] - block_mean) / block_mean < 0.10   # typical small sample: within 10% of block mean
    assert abs(s["tiny"] - block_mean) / block_mean < 0.22  # worst case bounded by weight n/(n+S)=2/12 of the gap
    big_bad = rows("bad", 80, 0.3, seed=7)
    s2 = technician_scores(pd.concat(base + [big_bad], ignore_index=True)).set_index("technician_id")["score"]
    assert s2["bad"] < 0.75 * block_mean                   # real evidence moves the score


@pytest.mark.m2
def test_delay_cause_mix():
    m = delay_cause_mix({"parts": 18 * 30, "budget": 60, "access": 0})
    assert abs(sum(m.values()) - 1.0) < 1e-9 and m["parts"] > 0.8
    assert sum(delay_cause_mix({}).values()) == 0.0


@pytest.mark.m2
def test_asset_stats_and_recurring():
    f = [(NOW - timedelta(days=d), NOW - timedelta(days=d) + timedelta(hours=10), "PUMP_FAILURE") for d in (80, 50, 20)]
    s = asset_stats(f, NOW - timedelta(days=400), NOW)
    assert s.recurring_failure and s.n_failures == 3 and s.mttr_h == pytest.approx(10.0)
    assert s.mtbf_days and abs(s.mtbf_days - (400 - 30 / 24) / 3) < 0.01
    assert not recurring_failure(["PUMP_FAILURE", "POWER_FAILURE", "PUMP_FAILURE"]) and not recurring_failure([])
    assert asset_stats([], None, NOW).mtbf_days is None


@pytest.mark.m2
def test_failure_model_concordance_on_known_weibull():  # M2-V24
    rng = np.random.default_rng(0)
    n = 300
    assets = pd.DataFrame(dict(asset_id=[f"a{i}" for i in range(n)],
                               install_date=[pd.Timestamp("2024-01-01")] * n,
                               source_type=rng.choice(["borewell", "tank", "pipeline"], n), pop_served=rng.integers(100, 3000, n)))
    scale = np.where(assets.source_type == "borewell", 40.0, 120.0)
    end = pd.Timestamp("2026-12-01"); fails = []
    for a, sc in zip(assets.asset_id, scale):
        t = pd.Timestamp("2024-01-01")
        while True:
            t = t + pd.Timedelta(days=float(sc * rng.weibull(1.3)))
            if t >= end:
                break
            r = t + pd.Timedelta(hours=12); fails.append((a, t, r)); t = r
    spells = build_spells(assets, pd.DataFrame(fails, columns=["asset_id", "opened_at", "restored_at"]), end.to_pydatetime())
    m = fit_failure_model(spells)
    assert m.concordance >= 0.60 and set(m.scores) == {"weibull_aft", "cox"}
    cov = pd.DataFrame([dict(age_years=1, n_prev=3, src_borewell=1.0, src_tank=0.0, log_pop=7, monsoon=0.0),
                        dict(age_years=1, n_prev=3, src_borewell=0.0, src_tank=1.0, log_pop=7, monsoon=0.0)])[FEATURES]
    r = m.risk(cov, np.array([20.0, 20.0]), 30.0)
    assert (r >= 0).all() and (r <= 1).all() and r[0] > r[1]      # shorter-scale borewell fails sooner


@pytest.mark.m2
def test_evidence_map_cases():  # M2-V08
    def s(**kw):
        d = dict(client_event_id="abcdefgh", geom=dict(lon=77, lat=13), t=NOW, consent_id=uuid4()); d.update(kw)
        return SignalSampleIn(**d)
    cases = [(s(rsrp_dbm=-95.0), Vote.WORKS), (s(rsrp_dbm=-120.0), Vote.BROKEN), (s(rsrp_dbm=-110.0), Vote.WORKS),
             (s(bars_reported=2), Vote.WORKS), (s(bars_reported=1), Vote.BROKEN),
             (s(effective_type="4g", rtt_ms=200.0), Vote.WORKS), (s(effective_type="4g", rtt_ms=900.0), Vote.BROKEN),
             (s(effective_type="2g", rtt_ms=100.0), Vote.BROKEN), (s(), Vote.BROKEN),
             (s(rsrp_dbm=-120.0, bars_reported=4), Vote.BROKEN)]
    for sample, want in cases:
        assert sample_to_vote(sample) == want
    assert evidence_to_vote(EvidenceKind.CITIZEN_REPORT, None) == Vote.BROKEN
    assert evidence_to_vote(EvidenceKind.CITIZEN_CONFIRMATION, Vote.WORKS) == Vote.WORKS
    assert evidence_to_vote(EvidenceKind.TECHNICIAN_PROOF, None) is None           # proof never votes
    assert evidence_to_vote(EvidenceKind.VOLUNTEER_PHOTO, None, {"label": "blocked"}) == Vote.BROKEN
    assert evidence_to_vote(EvidenceKind.VOLUNTEER_PHOTO, None, {"label": "clear"}) == Vote.WORKS
    assert evidence_to_vote(EvidenceKind.VOLUNTEER_PHOTO, None, {}) is None
    assert evidence_to_vote(EvidenceKind.SATELLITE_CHANGE, None, {"blockage_detected": True}) == Vote.BROKEN
    assert evidence_to_vote(EvidenceKind.OFFICIAL_RECORD, None) is None


@pytest.mark.m2
def test_belief_update_ci_decay_and_material_change():
    v = lambda val, c: VoteIn(rater_id=uuid4(), value=val, tpr=0.8, fpr=0.25, cluster_key=c, t=NOW)
    b0 = update_belief(BeliefObjectKind.ASSET, "a", 0.9, [], NOW)
    b1 = update_belief(BeliefObjectKind.ASSET, "a", 0.9, [v(Vote.BROKEN, "x"), v(Vote.BROKEN, "y")], NOW)
    assert b1.p_good < 0.4 < b0.p_good and b0.ci_low <= b0.p_good <= b0.ci_high
    more = update_belief(BeliefObjectKind.ASSET, "a", 0.9, [v(Vote.BROKEN, str(i)) for i in range(8)], NOW)
    assert (more.ci_high - more.ci_low) < (b1.ci_high - b1.ci_low)                 # more evidence, narrower CI
    assert decay_prior(0.9, 0.01, 0) == pytest.approx(0.9) and decay_prior(0.9, 0.01, 100) < 0.4
    assert material_change(None, b0) and material_change(b0, b1) and not material_change(b0, b0)
