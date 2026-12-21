"""OWNER: M1. Priority formula (§5.6), pure.

priority = severity_w[fault] * (1 + pop_served/p0) * age_factor(downtime_h)
           * (1 + dist_to_nearest_working_alt_m/d0) / max(sla_slack_h, eps)
age_factor(h) = 1 + ln(1 + h/24);  p0 = 500, d0 = 1500 m, eps = 1 h  (config/dispatch.yaml)"""
from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

DEFAULT_CFG: dict[str, Any] = {
    "version": "builtin",
    "faults": {
        "SOURCE_DRY": {"severity": 5, "weight": 5.0}, "PUMP_FAILURE": {"severity": 4, "weight": 4.0},
        "POWER_FAILURE": {"severity": 4, "weight": 3.5}, "FILTER_RO": {"severity": 4, "weight": 4.0},
        "PAYMENT_MODULE": {"severity": 3, "weight": 2.5}, "VANDALISM": {"severity": 3, "weight": 2.5},
        "LEAK": {"severity": 2, "weight": 1.5}, "OTHER": {"severity": 2, "weight": 1.0},
    },
    "priority": {"p0": 500, "d0_m": 1500, "eps_h": 1.0, "working_p_good": 0.8},
    "cost": {"rural_speed_kmh": 25, "skill_mismatch_min": 30, "workload_penalty_per_job": 10,
             "spare_part_wait_min_per_h": 60},
}


def _cfg_path() -> Path | None:
    for p in Path(__file__).resolve().parents:
        if (p / "config" / "dispatch.yaml").is_file():
            return p / "config" / "dispatch.yaml"
    return None


@dataclass(frozen=True)
class DispatchConfig:
    raw: dict[str, Any] = field(default_factory=lambda: DEFAULT_CFG)
    sha256: str = "builtin"

    @property
    def version(self) -> str:
        return str(self.raw.get("version", "builtin"))

    def severity(self, fault: str) -> int:
        return int(self.raw["faults"].get(fault, self.raw["faults"]["OTHER"])["severity"])

    def weight(self, fault: str) -> float:
        return float(self.raw["faults"].get(fault, self.raw["faults"]["OTHER"])["weight"])

    def p(self, key: str) -> float:
        return float(self.raw["priority"][key])

    def c(self, key: str) -> float:
        return float(self.raw["cost"][key])


@lru_cache(maxsize=1)
def load_config() -> DispatchConfig:
    p = _cfg_path()
    if p is None:
        return DispatchConfig()
    data = p.read_bytes()
    raw = yaml.safe_load(data)
    merged = {**DEFAULT_CFG, **raw}
    for k in ("faults", "priority", "cost"):
        merged[k] = {**DEFAULT_CFG[k], **(raw.get(k) or {})}
    return DispatchConfig(raw=merged, sha256=hashlib.sha256(data).hexdigest())


def age_factor(downtime_h: float) -> float:
    return 1.0 + math.log1p(max(downtime_h, 0.0) / 24.0)


def compute_priority(*, fault_code: str, pop_served: float | None, downtime_h: float,
                     dist_to_alt_m: float | None, sla_slack_h: float, cfg: DispatchConfig | None = None) -> float:
    cfg = cfg or load_config()
    pop = float(pop_served or 0.0)
    dist = float(dist_to_alt_m or 0.0)
    val = (cfg.weight(fault_code) * (1 + pop / cfg.p("p0")) * age_factor(downtime_h)
           * (1 + dist / cfg.p("d0_m")) / max(sla_slack_h, cfg.p("eps_h")))
    return round(val, 6)


def haversine_m(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    r = 6_371_000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))
