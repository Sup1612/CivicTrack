"""OWNER: M2. Shared helpers for the evaluation harness."""
from __future__ import annotations

import math
from collections import defaultdict
from datetime import datetime
from typing import Any

import numpy as np

from ..world import build_world

_CACHE: dict[tuple, dict[str, Any]] = {}


def world(seed: int, scenario: str | None = None, config: dict[str, Any] | None = None) -> dict[str, Any]:
    key = (seed, scenario, tuple(sorted((config or {}).items())))
    if key not in _CACHE:
        _CACHE[key] = build_world(seed, config, scenario)
    return _CACHE[key]


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 1.0)
    p = k / n; d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d; h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def hours(iso: str, start: datetime) -> float:
    return (datetime.fromisoformat(iso.replace("Z", "+00:00")) - start).total_seconds() / 3600.0


def cycle_votes(w: dict[str, Any]) -> dict[tuple[str, int], list[dict[str, Any]]]:
    start = datetime.fromisoformat(w["cfg"]["start"].replace("Z", "+00:00"))
    out: dict[tuple[str, int], list[dict[str, Any]]] = defaultdict(list)
    for e in w["sim"]["evidence"]:
        if e["kind"] == "citizen_confirmation":
            out[(e["ticket_id"], e["value"]["cycle"])].append(
                dict(rater_id=e["rater_id"], works=e["vote"] == "works", t_h=hours(e["t"], start), w=e["integrity_weight"],
                     flags=e["flags"], cluster=e["cluster_key"]))
    for v in out.values():
        v.sort(key=lambda x: (x["t_h"], x["rater_id"]))
    return out


def pct(xs: list[float], q: float) -> float | None:
    return float(np.percentile(xs, q)) if xs else None
