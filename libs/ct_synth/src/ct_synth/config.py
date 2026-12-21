"""OWNER: M2. Generator configuration + named adversarial scenarios."""
from __future__ import annotations

from typing import Any

DEFAULT: dict[str, Any] = dict(
    days=180, start="2026-06-01T00:00:00Z",
    n_blocks=4, n_panchayats=30, n_habitations=400, n_assets=150, n_technicians=8, n_raters=3000,
    n_towers=12, n_cascades=3, cascade_tanks=8,
    failure_shape=1.3, failure_scale_days=70.0, p_fraud=0.15, p_fix=0.92,
    frac_always_works=0.05, frac_spammers=0.03, frac_water_mitra=0.015, frac_household_clusters=0.15,
    response_scale=1.0, p_resp_reporter=0.80, p_resp_neighbour=0.40, p_resp_mitra=0.65, n_neighbours=5, window_h=72, max_reopens=3, p_remote=0.08,
    collusion=False, collusion_techs=3, collusion_votes=3, collusion_prob=0.7, remote_spam=False,
)

SCENARIOS: dict[str, dict[str, Any]] = {
    "baseline": {},
    "collusion": dict(collusion=True),                 # technician-allied raters vote 'works' from distinct devices
    "low_participation": dict(response_scale=0.25),
    "remote_spam": dict(remote_spam=True),
}


def make_config(config: dict[str, Any] | None = None, scenario: str | None = None) -> dict[str, Any]:
    cfg = dict(DEFAULT)
    if scenario:
        cfg.update(SCENARIOS[scenario])
    cfg.update(config or {})
    return cfg
