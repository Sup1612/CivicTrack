"""Smoke + invariant tests for the evaluation harness (the benchmark itself is run by `python -m ct_synth.eval run`)."""
import json

import pytest
from ct_synth.eval import certificate_eval, dispatch_eval, preventive_eval, run, verification_eval
from ct_synth.eval.common import wilson, world

pytestmark = pytest.mark.m2


def test_wilson_interval():
    lo, hi = wilson(5, 100)
    assert 0.02 < lo < 0.05 < hi < 0.12 and wilson(0, 0) == (0.0, 1.0) and wilson(0, 50)[0] == 0.0


def test_verification_eval_schema_and_ordering():
    r = verification_eval.evaluate_all([42])
    a = r["all_cycles"]
    assert a["claim_closes"]["verified_close_share"] == 1.0 and a["claim_closes"]["false_close_among_verified"] > 0.1
    assert a["protocol"]["false_close_among_verified"] < a["single_reporter"]["false_close_among_verified"] < a["claim_closes"]["false_close_among_verified"]
    assert {c["policy"] for c in r["curve"]} == {"protocol", "majority_unweighted", "single_reporter", "claim_closes"}
    alphas = [c for c in r["curve"] if c["policy"] == "protocol"]
    shares = [c["verified_close_share"] for c in alphas]
    assert shares == sorted(shares, reverse=True)                  # stricter alpha => fewer verified closures


def test_certificate_eval_and_tightness():
    r = certificate_eval.evaluate_scenario([42], None, resamples=12)
    for pop in ("all_closures", "verified_closures", "unverified_closures"):
        assert 0 <= r["populations"][pop]["coverage"] <= 1 and r["populations"][pop]["mean_upper_bound"] <= 1
    t = certificate_eval.tightness_curve(42)
    assert all(t["anytime"][i + 1] <= t["anytime"][i] for i in range(len(t["anytime"]) - 1)) and t["anytime"][-1] >= t["running_rate"][-1] - 0.2


def test_dispatch_conserves_jobs_and_is_deterministic():
    w = world(42)
    a = dispatch_eval.simulate(w, "fifo", 1); b = dispatch_eval.simulate(w, "fifo", 1)
    assert a == b and a["n"] == len(w["sim"]["tickets"])
    assert dispatch_eval.simulate(w, "priority_matching", 1)["n"] == a["n"]
    assert dispatch_eval.simulate(w, "nearest", 2)["median_ttr_h"] <= dispatch_eval.simulate(w, "nearest", 1)["median_ttr_h"]     # more technicians never hurt


def test_preventive_eval_policies():
    r = preventive_eval.evaluate_world(42)
    assert set(r["policies"]) == {"random", "oldest_first", "risk_model"} and all(v["visits"] > 0 for v in r["policies"].values())
    assert r["oracle_concordance"] > 0.5


def test_cli_end_to_end(tmp_path):
    assert run.main(["run", "--seed", "42", "--seeds", "1", "--out", str(tmp_path), "--resamples", "4"]) == 0
    for f in ("verification", "certificate", "dispatch", "preventive", "summary"):
        json.loads((tmp_path / f"{f}.json").read_text())
    assert len(list((tmp_path / "figures").glob("*.png"))) == 5
