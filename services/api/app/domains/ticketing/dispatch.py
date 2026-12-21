"""OWNER: M1. Technician assignment as min-cost bipartite matching (pure solver + DB service wrapper).

cost(ticket, technician) = travel_time_min + skill_mismatch(0|30) + workload_penalty(10 * open_jobs)
                           + spare_part_wait_h * 60
travel_time_min = haversine(home, asset) / 25 km/h rural speed.  Each technician is expanded into
(capacity - open_jobs) slots; slot k carries workload penalty 10*(open_jobs + k), so the solver fills the least
loaded people first. If tickets exceed slots, the highest-priority tickets are matched and the rest are explained.
Accepted tickets (IN_REPAIR and later) are never re-matched: only TRIAGED tickets enter the problem."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
from scipy.optimize import linear_sum_assignment

from app.domains.ticketing.priority import DispatchConfig, haversine_m, load_config

SOLVER_VERSION = "lsa-1.0"
INF = 1e9


@dataclass
class TicketJob:
    id: Any
    lon: float
    lat: float
    fault_code: str
    asset_class: str
    priority: float
    opened_at: Any = None
    severity: int = 3


@dataclass
class Tech:
    id: Any
    lon: float
    lat: float
    skills: list[str]
    capacity: int
    open_jobs: int = 0
    spare_part_wait_h: float = 0.0


@dataclass
class Match:
    ticket_id: Any
    technician_id: Any
    cost: float


@dataclass
class DispatchResult:
    matches: list[Match] = field(default_factory=list)
    unassigned: dict[Any, str] = field(default_factory=dict)  # ticket_id -> explanation
    solver_version: str = SOLVER_VERSION
    policy: str = "min_cost"

    @property
    def total_cost(self) -> float:
        return round(sum(m.cost for m in self.matches), 4)


def travel_min(t: TicketJob, k: Tech, cfg: DispatchConfig) -> float:
    return haversine_m(k.lon, k.lat, t.lon, t.lat) / (cfg.c("rural_speed_kmh") * 1000.0 / 60.0)


def skill_mismatch(t: TicketJob, k: Tech, cfg: DispatchConfig) -> float:
    if not k.skills:
        return 0.0
    ok = t.fault_code in k.skills or t.asset_class in k.skills or "*" in k.skills
    return 0.0 if ok else cfg.c("skill_mismatch_min")


def pair_cost(t: TicketJob, k: Tech, extra_jobs: int = 0, cfg: DispatchConfig | None = None) -> float:
    cfg = cfg or load_config()
    return (travel_min(t, k, cfg) + skill_mismatch(t, k, cfg)
            + cfg.c("workload_penalty_per_job") * (k.open_jobs + extra_jobs)
            + k.spare_part_wait_h * cfg.c("spare_part_wait_min_per_h"))


def solve(tickets: list[TicketJob], techs: list[Tech], cfg: DispatchConfig | None = None) -> DispatchResult:
    cfg = cfg or load_config()
    res = DispatchResult()
    slots: list[tuple[Tech, int]] = [(k, j) for k in techs for j in range(max(k.capacity - k.open_jobs, 0))]
    if not tickets:
        return res
    if not slots:
        res.unassigned = {t.id: "no technician has free capacity" for t in tickets}
        return res
    ranked = sorted(tickets, key=lambda t: -t.priority)
    chosen, overflow = ranked[: len(slots)], ranked[len(slots):]
    for t in overflow:
        res.unassigned[t.id] = "all technician capacity used by higher-priority tickets"
    cost = np.empty((len(chosen), len(slots)))
    for i, t in enumerate(chosen):
        for j, (k, extra) in enumerate(slots):
            cost[i, j] = pair_cost(t, k, extra, cfg)
    rows, cols = linear_sum_assignment(cost)
    for i, j in zip(rows.tolist(), cols.tolist(), strict=True):
        res.matches.append(Match(chosen[i].id, slots[j][0].id, round(float(cost[i, j]), 4)))
    return res


def greedy_nearest(tickets: list[TicketJob], techs: list[Tech], cfg: DispatchConfig | None = None,
                   order: str = "priority") -> DispatchResult:
    """Baseline: walk tickets in `order` (priority|fifo|severity) and give each to the cheapest free technician."""
    cfg = cfg or load_config()
    res = DispatchResult(policy=f"greedy_{order}")
    used = {k.id: 0 for k in techs}
    key = {"priority": lambda t: -t.priority, "fifo": lambda t: (t.opened_at is None, t.opened_at),
           "severity": lambda t: (-t.severity, -t.priority)}[order]
    for t in sorted(tickets, key=key):
        best: tuple[float, Tech] | None = None
        for k in techs:
            if k.open_jobs + used[k.id] >= k.capacity:
                continue
            c = pair_cost(t, k, used[k.id], cfg)
            if best is None or c < best[0]:
                best = (c, k)
        if best is None:
            res.unassigned[t.id] = "no technician has free capacity"
            continue
        used[best[1].id] += 1
        res.matches.append(Match(t.id, best[1].id, round(best[0], 4)))
    return res
