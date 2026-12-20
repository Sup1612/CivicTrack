"""OWNER: M2. Verification protocol vs baselines on the SAME votes (M2-V28).
Policies: claim_closes | single_reporter | majority_unweighted (net margin 2) | protocol (class priors) | protocol_ds (Dawid-Skene fit on the first half)."""
from __future__ import annotations

import datetime as _dt
import uuid as _uuid
from collections.abc import Callable
from datetime import timedelta
from typing import Any

from civictrack_contracts.enums import VerificationAction, Vote
from civictrack_contracts.models import VerificationInput, VoteIn
from ct_belief import dawid_skene
from ct_belief.config import verification_config
from ct_belief.verification import evaluate

from .common import cycle_votes, pct, wilson, world

_START = _dt.datetime(2026, 6, 1, tzinfo=_dt.UTC)
Outcome = tuple[str, int, float]    # action ('close'|'reopen'|'none'), votes used, hours after claim


def p_claim_for(_cyc: dict[str, Any]) -> float:
    return 0.7


def run_protocol(votes: list[dict[str, Any]], claim_h: float, rel: Callable[[str], tuple[float, float]], alpha: float,
                 beta: float = 0.10) -> Outcome:
    cast: list[VoteIn] = []
    for v in votes:
        tpr, fpr = rel(v["rater_id"])
        cast.append(VoteIn(rater_id=_uuid.UUID(v["rater_id"]), value=Vote.WORKS if v["works"] else Vote.BROKEN, tpr=tpr, fpr=fpr,
                           cluster_key=v["cluster"], integrity_weight=v["w"], flags=v["flags"], t=_START + timedelta(hours=v["t_h"])))
        d = evaluate(VerificationInput(ticket_id=_uuid.uuid4(), p_claim=0.7, votes=cast, alpha=alpha, beta=beta,
                                       window_ends_at=_START + timedelta(hours=claim_h + 72), now=_START + timedelta(hours=v["t_h"])))
        if d.action == VerificationAction.CLOSE_VERIFIED:
            return "close", len(cast), v["t_h"] - claim_h
        if d.action == VerificationAction.REOPEN_ESCALATE:
            return "reopen", len(cast), v["t_h"] - claim_h
    return "none", len(cast), 72.0


def run_majority(votes: list[dict[str, Any]], claim_h: float, margin: int = 2) -> Outcome:
    net = 0
    for i, v in enumerate(votes, 1):
        net += 1 if v["works"] else -1
        if net >= margin:
            return "close", i, v["t_h"] - claim_h
        if net <= -margin:
            return "reopen", i, v["t_h"] - claim_h
    return "none", len(votes), 72.0


def run_single(votes: list[dict[str, Any]], claim_h: float) -> Outcome:
    if not votes:
        return "none", 0, 72.0
    v = votes[0]
    return ("close" if v["works"] else "reopen"), 1, v["t_h"] - claim_h


def summarise(rows: list[tuple[Outcome, bool]]) -> dict[str, Any]:
    n = len(rows)
    closes = [(o, tw) for o, tw in rows if o[0] == "close"]
    reopens = [(o, tw) for o, tw in rows if o[0] == "reopen"]
    working = [(o, tw) for o, tw in rows if tw]
    broken = [(o, tw) for o, tw in rows if not tw]
    fc = sum(1 for _, tw in closes if not tw)
    fr = sum(1 for o, _ in working if o[0] == "reopen")
    cb = sum(1 for o, _ in broken if o[0] == "close")
    lo, hi = wilson(fc, len(closes))
    return dict(n_cycles=n, verified_close_share=len(closes) / n if n else None, n_verified=len(closes),
                false_close_among_verified=fc / len(closes) if closes else None, false_close_ci95=[lo, hi],
                p_close_given_broken=cb / len(broken) if broken else None,
                false_reopen_rate=fr / len(working) if working else None, reopen_share=len(reopens) / n if n else None,
                median_votes_to_close=pct([o[1] for o, _ in closes], 50), median_hours_to_close=pct([o[2] for o, _ in closes], 50),
                p90_hours_to_close=pct([o[2] for o, _ in closes], 90))


def collect(worlds: list[dict[str, Any]]) -> list[dict[str, Any]]:
    cycles = []
    for w in worlds:
        cv = cycle_votes(w)
        for c in w["sim"]["cycles"]:
            cycles.append(dict(seed=w["seed"], claim_h=c["claim_h"], truth=c["truth_working"], votes=cv.get((c["ticket_id"], c["cycle"]), []),
                               ticket_id=c["ticket_id"]))
    cycles.sort(key=lambda c: (c["claim_h"], c["ticket_id"]))
    return cycles


def evaluate_all(seeds: list[int], scenario: str | None = None) -> dict[str, Any]:
    worlds = [world(s, scenario) for s in seeds]
    cls = {r["id"]: r["cls"] for w in worlds for r in w["static"]["raters"]}
    pri = verification_config().rater_class_priors
    prior_rel = lambda rid: pri[cls[rid]]                    # noqa: E731
    cycles = collect(worlds)
    half = len(cycles) // 2
    train, test = cycles[:half], cycles[half:]
    # Dawid-Skene on TRAIN votes only (no truth used)
    rows = [(f"{c['seed']}-{c['ticket_id']}-{k}", v["rater_id"], int(v["works"])) for k, c in enumerate(train) for v in c["votes"]]
    rater_priors = {rid: pri[cls[rid]] for rid in {r[1] for r in rows}}
    est = dawid_skene.fit(rows, rater_priors=rater_priors, prior_strength=10.0)
    ds_rel = lambda rid: est.get(rid, prior_rel(rid))        # noqa: E731

    def apply(cs: list[dict[str, Any]], policy: str) -> dict[str, Any]:
        out: list[tuple[Outcome, bool]] = []
        for c in cs:
            if policy == "claim_closes":
                o: Outcome = ("close", 0, 0.0)
            elif policy == "single_reporter":
                o = run_single(c["votes"], c["claim_h"])
            elif policy == "majority_unweighted":
                o = run_majority(c["votes"], c["claim_h"])
            elif policy == "protocol":
                o = run_protocol(c["votes"], c["claim_h"], prior_rel, 0.05)
            else:
                o = run_protocol(c["votes"], c["claim_h"], ds_rel, 0.05)
            out.append((o, c["truth"]))
        return summarise(out)

    pols = ["claim_closes", "single_reporter", "majority_unweighted", "protocol", "protocol_ds"]
    result: dict[str, Any] = dict(scenario=scenario or "baseline", seeds=seeds, n_cycles_all=len(cycles), n_cycles_test_half=len(test),
                                  test_half={p: apply(test, p) for p in pols},
                                  all_cycles={p: apply(cycles, p) for p in pols if p != "protocol_ds"})
    curve = []
    for a in (0.2, 0.1, 0.05, 0.02, 0.01, 0.005):
        s = summarise([(run_protocol(c["votes"], c["claim_h"], prior_rel, a), c["truth"]) for c in cycles])
        curve.append(dict(policy="protocol", alpha=a, **{k: s[k] for k in ("false_close_among_verified", "median_votes_to_close", "verified_close_share")}))
    for m in (1, 2, 3):
        s = summarise([(run_majority(c["votes"], c["claim_h"], m), c["truth"]) for c in cycles])
        curve.append(dict(policy="majority_unweighted", margin=m, **{k: s[k] for k in ("false_close_among_verified", "median_votes_to_close", "verified_close_share")}))
    for p in ("single_reporter", "claim_closes"):
        s = result["all_cycles"][p]
        curve.append(dict(policy=p, **{k: s[k] for k in ("false_close_among_verified", "median_votes_to_close", "verified_close_share")}))
    result["curve"] = curve
    # reliability recovery diagnostics (evaluation-only: uses truth_* to score the estimator)
    truth = {r["id"]: (r["truth_tpr"], r["truth_fpr"], r["truth_kind"]) for w in worlds for r in w["static"]["raters"]}
    import numpy as np
    honest = [(rid, e) for rid, e in est.items() if truth[rid][2] == "honest"]
    if honest:
        result["reliability_fit"] = dict(n_raters_fitted=len(est), rmse_tpr=float(np.sqrt(np.mean([(e[0] - truth[r][0]) ** 2 for r, e in honest]))),
                                         rmse_fpr=float(np.sqrt(np.mean([(e[1] - truth[r][1]) ** 2 for r, e in honest]))))
    return result
