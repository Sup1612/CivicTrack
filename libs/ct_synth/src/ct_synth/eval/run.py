"""OWNER: M2. CLI: python -m ct_synth.eval run --seed 42 --seeds 5 --out results/
Deterministic. Writes verification.json, certificate.json, dispatch.json, preventive.json, summary.json, figures/*.png."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import numpy as np

from . import certificate_eval, dispatch_eval, figures, preventive_eval, verification_eval


def _w(path: Path, obj: Any) -> None:
    path.write_text(json.dumps(obj, indent=2, sort_keys=True, default=float) + "\n")


def acceptance(ver: dict[str, Any], scen: dict[str, Any], cert: dict[str, Any], tight: dict[str, Any], prev: dict[str, Any]) -> dict[str, Any]:
    """Go/no-go (a) per the project PDF: beat naive closure and single-reporter with NON-OVERLAPPING 95% intervals,
    keep the audit bound valid and tightening. Majority-vote criteria are reported honestly (tie on a clean world)."""
    a = ver["all_cycles"]; p = a["protocol"]
    chk: dict[str, Any] = {}

    def add(k: str, ok: bool, value: Any, threshold: Any, note: str = "") -> None:
        chk[k] = dict(passed=bool(ok), value=value, threshold=threshold, note=note)
    add("A1_protocol_false_close_le_0.06", p["false_close_among_verified"] <= 0.06, p["false_close_among_verified"], 0.06)
    add("A2_protocol_median_votes_le_3", p["median_votes_to_close"] <= 3, p["median_votes_to_close"], 3)
    for key, name in (("claim_closes", "A3"), ("single_reporter", "A4")):
        add(f"{name}_protocol_beats_{key}_nonoverlapping_ci", p["false_close_ci95"][1] < a[key]["false_close_ci95"][0],
            dict(protocol=p["false_close_ci95"], baseline=a[key]["false_close_ci95"]), "protocol upper < baseline lower",
            f"false-close ratio {a[key]['false_close_among_verified'] / max(p['false_close_among_verified'], 1e-9):.2f}x")
    sc_all = {"baseline": ver, **scen}
    worse = {k: v["all_cycles"]["protocol"]["false_close_among_verified"] - v["all_cycles"]["majority_unweighted"]["false_close_among_verified"] for k, v in sc_all.items()}
    add("A5a_protocol_not_worse_than_majority_in_any_scenario", all(d <= 0.005 for d in worse.values()), worse, "<= +0.005")
    rs = scen["remote_spam"]["all_cycles"]
    add("A5b_protocol_beats_majority_under_remote_spam_nonoverlapping_ci", rs["protocol"]["false_close_ci95"][1] < rs["majority_unweighted"]["false_close_ci95"][0],
        dict(protocol=rs["protocol"]["false_close_ci95"], majority=rs["majority_unweighted"]["false_close_ci95"]), "protocol upper < majority lower")
    add("A5c_protocol_fewer_false_reopens_than_majority_baseline", p["false_reopen_rate"] < a["majority_unweighted"]["false_reopen_rate"],
        dict(protocol=p["false_reopen_rate"], majority=a["majority_unweighted"]["false_reopen_rate"]), "protocol < majority")
    th = ver["test_half"]
    add("A6_protocol_ds_not_worse_than_protocol", (th["protocol_ds"]["false_close_among_verified"] or 0) <= (th["protocol"]["false_close_among_verified"] or 0) + 0.005,
        dict(ds=th["protocol_ds"]["false_close_among_verified"], class_prior=th["protocol"]["false_close_among_verified"]), "ds <= protocol + 0.005")
    for sc in ("baseline", "baseline_strict_design", "collusion"):
        for pop, v in cert[sc]["populations"].items():
            add(f"A7_certificate_coverage_{sc}_{pop}_ge_0.95", v["coverage"] >= 0.95, v["coverage"], 0.95)
    mono = all(tight["anytime"][i + 1] <= tight["anytime"][i] + 1e-12 for i in range(len(tight["anytime"]) - 1))
    add("A8_certificate_monotone_tightening", mono, mono, True)
    cb = cert["baseline"]["populations"]["verified_closures"]; cc = cert["collusion"]["populations"]["verified_closures"]
    add("A9a_collusion_fools_the_posterior (true false-verified rate > alpha)", cc["mean_true_false_closure_rate"] > 0.05,
        dict(baseline=cb["mean_true_false_closure_rate"], collusion=cc["mean_true_false_closure_rate"]), "> 0.05")
    add("A9b_certificate_reflects_collusion (bound rises and still covers)", cc["mean_upper_bound"] > cb["mean_upper_bound"] and cc["coverage"] >= 0.95,
        dict(baseline_bound=cb["mean_upper_bound"], collusion_bound=cc["mean_upper_bound"], coverage=cc["coverage"]), "bound up, coverage >= 0.95")
    pr = prev["policies"]
    add("A10_risk_model_beats_random_and_oldest_pop_weighted", pr["risk_model"]["avoided_pop_weighted_per_visit"] > max(pr["random"]["avoided_pop_weighted_per_visit"], pr["oldest_first"]["avoided_pop_weighted_per_visit"]),
        {k: v["avoided_pop_weighted_per_visit"] for k, v in pr.items()}, "risk_model > both",
        "unweighted avoided days per visit is NOT better (the ranking targets populous assets by design)")
    mc = float(np.mean(prev["held_out_concordance"])); oc = float(np.mean(prev["oracle_concordance"]))
    add("A11_failure_model_concordance_within_0.05_of_oracle_and_ge_0.55", mc >= oc - 0.05 and mc >= 0.55, dict(model=mc, oracle=oc), "model >= oracle-0.05 and >= 0.55",
        "oracle = ranking by the generator's true Weibull scale; the process itself caps concordance near 0.6")
    return chk


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="ct_synth.eval")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--seed", type=int, default=42); r.add_argument("--seeds", type=int, default=5)
    r.add_argument("--out", default="results"); r.add_argument("--resamples", type=int, default=200)
    r.add_argument("--mlflow", action="store_true")
    args = ap.parse_args(argv)
    seeds = list(range(args.seed, args.seed + args.seeds))
    out = Path(args.out); (out / "figures").mkdir(parents=True, exist_ok=True)
    ver = verification_eval.evaluate_all(seeds)
    scen = {s: verification_eval.evaluate_all(seeds, s) for s in ("collusion", "low_participation", "remote_spam")}
    cert = {"baseline": certificate_eval.evaluate_scenario(seeds, None, args.resamples),
            "baseline_strict_design": certificate_eval.evaluate_scenario(seeds, None, args.resamples, minimum=0),
            "collusion": certificate_eval.evaluate_scenario(seeds, "collusion", args.resamples)}
    tight = certificate_eval.tightness_curve(args.seed)
    disp = {f"n_tech_{k}": dispatch_eval.evaluate_all(seeds, k) for k in (1, 2)}; prev = preventive_eval.evaluate_all(seeds)
    _w(out / "verification.json", dict(baseline=ver, scenarios=scen)); _w(out / "certificate.json", dict(scenarios=cert, tightness=tight))
    _w(out / "dispatch.json", disp); _w(out / "preventive.json", prev)
    chk = acceptance(ver, scen, cert, tight, prev)
    _w(out / "summary.json", dict(seed=args.seed, seeds=seeds, acceptance=chk, all_passed=all(v["passed"] for v in chk.values())))
    f = out / "figures"
    figures.verification_tradeoff(ver, f / "verification_tradeoff.png"); figures.certificate_tightness(tight, f / "certificate_tightness.png")
    figures.collusion(cert["baseline"], cert["collusion"], f / "collusion.png")
    figures.bars(disp["n_tech_1"]["policies"], "pop_weighted_mean_ttr_h", "Dispatch (1 technician, stress): pop-weighted time to repair", "hours", f / "dispatch.png")
    figures.bars(prev["policies"], "avoided_pop_weighted_per_visit", "Preventive visits: avoided downtime per visit", "pop-weighted days / visit", f / "preventive.png")
    if args.mlflow:
        try:
            import mlflow
            mlflow.set_experiment("civictrack-m2-benchmark")
            with mlflow.start_run(run_name=f"seed-{args.seed}"):
                mlflow.log_params(dict(seed=args.seed, seeds=args.seeds, resamples=args.resamples))
                for k, v in chk.items():
                    mlflow.log_metric(k[:240].replace(".", "_"), float(v["passed"]))
                mlflow.log_artifacts(str(out))
        except ImportError:
            print("mlflow not installed; skipping")
    for k, v in chk.items():
        print(("PASS " if v["passed"] else "FAIL ") + k, v["value"] if not isinstance(v["value"], dict) else v["value"])
    print("ALL PASSED" if all(v["passed"] for v in chk.values()) else "SOME FAILED")
    return 0
