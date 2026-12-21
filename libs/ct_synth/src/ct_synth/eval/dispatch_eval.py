"""OWNER: M2. Dispatch policies replayed on the synthetic ticket stream (M2-V28 dispatch rows).
Stress setting: few technicians (default 2) so queues form. Policies: fifo | nearest | severity | priority_matching (M1 formula + min-cost matching).
NOTE: M1's production dispatch will be plugged in through `domains/ticketing/policies.py`; this module is the reference harness."""
from __future__ import annotations

import math
from typing import Any

import numpy as np
from scipy.optimize import linear_sum_assignment

from ..simulate import SLA_H, dist_m
from .common import pct, world

SEV_W = {5: 2.0, 4: 1.5, 3: 1.0, 2: 0.6, 1: 0.4}
SPEED_M_PER_H = 25_000.0


def _jobs(w: dict[str, Any]) -> list[dict[str, Any]]:
    assets = {a["id"]: a for a in w["static"]["assets"]}
    others = {}
    for a in w["static"]["assets"]:
        others[a["id"]] = min(dist_m(a["lon"], a["lat"], b["lon"], b["lat"]) for b in w["static"]["assets"] if b["id"] != a["id"])
    jobs = []
    for t in w["sim"]["tickets"]:
        a = assets[t["asset_id"]]
        delay = max(t["service_h"] - t["work_h"], 0.0)
        jobs.append(dict(id=t["id"], arrival=t["opened_h"], sev=t["severity"], lon=a["lon"], lat=a["lat"], pop=t["pop_served"], work=t["work_h"],
                         delay=delay, deadline=t["opened_h"] + SLA_H[t["severity"]] + delay, d_alt=others[a["id"]]))
    jobs.sort(key=lambda j: (j["arrival"], j["id"]))
    return jobs


def _priority(j: dict[str, Any], now: float) -> float:
    wait = max(now - j["arrival"], 0.0)
    slack = max(j["deadline"] - now, 1.0)
    return SEV_W[j["sev"]] * (1 + j["pop"] / 500.0) * (1 + math.log1p(wait / 24.0)) * (1 + j["d_alt"] / 1500.0) / slack


def simulate(w: dict[str, Any], policy: str, n_tech: int = 2) -> dict[str, Any]:
    jobs = _jobs(w)
    techs = [dict(lon=t["home"]["lon"], lat=t["home"]["lat"], free=0.0) for t in w["static"]["technicians"][:n_tech]]
    waiting: list[dict[str, Any]] = []; i = 0; now = 0.0; done: list[tuple[dict[str, Any], float]] = []

    def travel_h(t, j): return dist_m(t["lon"], t["lat"], j["lon"], j["lat"]) / SPEED_M_PER_H

    def start(t, j, at):
        th = travel_h(t, j); busy_until = at + th + j["work"]
        done.append((j, busy_until + j["delay"] - j["arrival"]))
        t.update(free=busy_until, lon=j["lon"], lat=j["lat"])

    while i < len(jobs) or waiting:
        nxt_free = min(t["free"] for t in techs)
        if not waiting:
            now = max(now, jobs[i]["arrival"])
        else:
            now = max(now, nxt_free)
        while i < len(jobs) and jobs[i]["arrival"] <= now:
            waiting.append(jobs[i]); i += 1
        free = [t for t in techs if t["free"] <= now]
        if not waiting or not free:
            continue
        if policy == "priority_matching":
            top = sorted(waiting, key=lambda j: -_priority(j, now))[: len(free)]
            cost = np.array([[travel_h(t, j) for j in top] for t in free])
            r, c = linear_sum_assignment(cost)
            for ti, ji in zip(r, c):
                start(free[ti], top[ji], now); waiting.remove(top[ji])
        else:
            if policy == "nearest":                                   # closest (technician, ticket) pair
                _, idx, ti = min((travel_h(t, j), idx, ti) for ti, t in enumerate(free) for idx, j in enumerate(waiting))
                t, j = free[ti], waiting[idx]
            else:
                if policy == "fifo":
                    j = min(waiting, key=lambda x: (x["arrival"], x["id"]))
                else:                                                 # severity first, then oldest
                    j = min(waiting, key=lambda x: (-x["sev"], x["arrival"], x["id"]))
                t = min(free, key=lambda tt: travel_h(tt, j))
            start(t, j, now); waiting.remove(j)
    ttr = [x[1] for x in done]
    breaches = sum(1 for j, d in done if j["arrival"] + d > j["deadline"])
    pops = np.array([j["pop"] for j, _ in done], float)
    return dict(n=len(done), median_ttr_h=pct(ttr, 50), p90_ttr_h=pct(ttr, 90), sla_breach_share=breaches / len(done) if done else None,
                pop_weighted_mean_ttr_h=float((pops * np.array(ttr)).sum() / pops.sum()) if len(done) else None,
                pop_weighted_downtime_days=float((pops * np.array(ttr) / 24.0).sum()))


def evaluate_all(seeds: list[int], n_tech: int = 2) -> dict[str, Any]:
    out: dict[str, Any] = {"n_technicians": n_tech, "seeds": seeds, "policies": {}}
    for pol in ("fifo", "nearest", "severity", "priority_matching"):
        per = [simulate(world(s), pol, n_tech) for s in seeds]
        out["policies"][pol] = {k: float(np.mean([p[k] for p in per])) for k in per[0]}
    return out
