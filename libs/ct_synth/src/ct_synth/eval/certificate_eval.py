"""OWNER: M2. Audit certificate under realistic and adversarial worlds (M2-V11/V29).
Population = every closure (VERIFIED + UNVERIFIED). Audits: uniform random within panchayat strata, 10% (min 3).
Validity check: over many random audit samples, how often is bound >= TRUE false-closure rate of the population?"""
from __future__ import annotations

import datetime as _dt
import uuid as _uuid
from typing import Any

import numpy as np
from civictrack_contracts.enums import AuditKind, AuditPopulation
from civictrack_contracts.models import AuditOutcome
from ct_belief import audit as A

from .common import world

T0 = _dt.datetime(2026, 6, 1, tzinfo=_dt.UTC)


def _pop_of(t: dict[str, Any]) -> AuditPopulation:
    return AuditPopulation.VERIFIED_CLOSURES if t["final_state"] == "VERIFIED_CLOSED" else AuditPopulation.UNVERIFIED_CLOSURES


def evaluate_scenario(seeds: list[int], scenario: str | None, resamples: int = 200, minimum: int = 3) -> dict[str, Any]:
    res: dict[str, Any] = {}
    for population in (AuditPopulation.ALL_CLOSURES, AuditPopulation.VERIFIED_CLOSURES, AuditPopulation.UNVERIFIED_CLOSURES):
        covered = tot = 0; bounds: list[float] = []; ns: list[int] = []; truth_rates: list[float] = []; k_false: list[int] = []
        for sd in seeds:
            w = world(sd, scenario)
            closed = [t for t in w["sim"]["tickets"] if t["final_state"] in ("VERIFIED_CLOSED", "UNVERIFIED_CLOSED")]
            pool = [t for t in closed if population == AuditPopulation.ALL_CLOSURES or _pop_of(t) == population]
            if len(pool) < 10:
                continue
            true_rate = float(np.mean([bool(t["truth_false_close"]) for t in pool]))
            by_id = {t["id"]: t for t in pool}
            strata: dict[str, list[_uuid.UUID]] = {}
            for t in pool:
                strata.setdefault(t["panchayat_id"], []).append(_uuid.UUID(t["id"]))
            for r in range(resamples):
                chosen = A.sample_fraction(strata, seed=10_000 * sd + r, minimum=minimum)
                outs = [AuditOutcome(audit_id=_uuid.uuid4(), ticket_id=tid, stratum=by_id[str(tid)]["panchayat_id"], audit_kind=AuditKind.RANDOM,
                                     population=_pop_of(by_id[str(tid)]), sampled_at=T0,
                                     audited_at=T0 + _dt.timedelta(hours=by_id[str(tid)]["closed_h"]),
                                     still_broken=bool(by_id[str(tid)]["truth_false_close"])) for tid in chosen]
                c = A.certificate(outs, f"district:demo-{sd}", population)
                covered += int(c.upper_bound >= true_rate); tot += 1
                bounds.append(c.upper_bound); ns.append(c.n_audits); truth_rates.append(true_rate); k_false.append(c.n_false_closures)
        if tot:
            res[population.value] = dict(coverage=covered / tot, n_samples=tot, mean_upper_bound=float(np.mean(bounds)), mean_n_audits=float(np.mean(ns)),
                                         mean_true_false_closure_rate=float(np.mean(truth_rates)), mean_false_found=float(np.mean(k_false)),
                                         mean_cp_fixed_n_bound=float(np.mean([A.clopper_pearson_upper(n, k) for n, k in zip(ns, k_false)])))
    return dict(scenario=scenario or "baseline", seeds=seeds, resamples=resamples, min_audits_per_stratum=minimum, populations=res)


def tightness_curve(seed: int, scenario: str | None = None, n_max: int = 200) -> dict[str, Any]:
    """One chronological audit sequence: anytime-valid bound vs exact fixed-n bound vs running estimate (figure data)."""
    w = world(seed, scenario)
    closed = sorted([t for t in w["sim"]["tickets"] if t["final_state"] in ("VERIFIED_CLOSED", "UNVERIFIED_CLOSED")], key=lambda t: t["closed_h"])
    rng = np.random.default_rng(seed)
    idx = sorted(rng.choice(len(closed), size=min(n_max, len(closed)), replace=False))
    xs = [1.0 if closed[i]["truth_false_close"] else 0.0 for i in idx]
    seq = A.bound_sequence(xs)
    cp = [A.clopper_pearson_upper(i + 1, int(sum(xs[: i + 1]))) for i in range(len(xs))]
    return dict(n=list(range(1, len(xs) + 1)), anytime=[float(v) for v in seq], clopper_pearson=cp,
                running_rate=[float(np.mean(xs[: i + 1])) for i in range(len(xs))], true_rate=float(np.mean([bool(t["truth_false_close"]) for t in closed])))
