"""OWNER: M2. Typed access to config/*.yaml (cached)."""
from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

_DIR = Path(__file__).parent / "config"


def _load(name: str) -> dict[str, Any]:
    data = yaml.safe_load((_DIR / name).read_text())
    assert isinstance(data, dict)
    return data


@dataclass(frozen=True)
class VerificationConfig:
    alpha: float = 0.05
    beta: float = 0.10
    min_votes: float = 2.0
    p_claim_default: float = 0.70
    claim_prior_a: float = 7.0
    claim_prior_b: float = 3.0
    silence_llr: float = -0.1
    silence_cap: int = 5
    flag_factors: dict[str, float] = field(default_factory=lambda: {"tech_linked": 0.25, "reporter_linked": 0.5})
    rater_class_priors: dict[str, tuple[float, float]] = field(default_factory=dict)
    prior_strength: float = 10.0


@lru_cache(maxsize=1)
def verification_config() -> VerificationConfig:
    d = _load("verification.yaml")
    d["rater_class_priors"] = {k: (float(v[0]), float(v[1])) for k, v in d["rater_class_priors"].items()}
    d["silence_cap"] = int(d["silence_cap"])
    return VerificationConfig(**d)


@lru_cache(maxsize=1)
def evidence_map_config() -> dict[str, Any]:
    return _load("evidence_map.yaml")
