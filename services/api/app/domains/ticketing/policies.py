"""OWNER: M1. Dispatch policy plug-ins so M2's evaluation harness can replay baselines on synthetic data.

Every policy has the signature  policy(tickets: list[TicketJob], techs: list[Tech]) -> DispatchResult
    min_cost            the production solver (linear_sum_assignment)
    fifo                oldest ticket first, cheapest free technician
    nearest_technician  highest priority first, cheapest (≈ nearest) free technician
    severity_only       highest severity first, cheapest free technician"""
from __future__ import annotations

from collections.abc import Callable

from app.domains.ticketing.dispatch import DispatchResult, Tech, TicketJob, greedy_nearest, solve

Policy = Callable[[list[TicketJob], list[Tech]], DispatchResult]


def min_cost(tickets: list[TicketJob], techs: list[Tech]) -> DispatchResult:
    return solve(tickets, techs)


def fifo(tickets: list[TicketJob], techs: list[Tech]) -> DispatchResult:
    r = greedy_nearest(tickets, techs, order="fifo")
    r.policy = "fifo"
    return r


def nearest_technician(tickets: list[TicketJob], techs: list[Tech]) -> DispatchResult:
    r = greedy_nearest(tickets, techs, order="priority")
    r.policy = "nearest_technician"
    return r


def severity_only(tickets: list[TicketJob], techs: list[Tech]) -> DispatchResult:
    r = greedy_nearest(tickets, techs, order="severity")
    r.policy = "severity_only"
    return r


POLICIES: dict[str, Policy] = {"min_cost": min_cost, "fifo": fifo, "nearest_technician": nearest_technician,
                               "severity_only": severity_only}

__all__ = ["POLICIES", "Policy", "TicketJob", "Tech", "DispatchResult", "min_cost", "fifo", "nearest_technician",
           "severity_only"]
