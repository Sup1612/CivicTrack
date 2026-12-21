"""OWNER: M3. Preventive-visit benefit (spec 6.A, "Preventive visits plug-in").

M2 supplies the candidates with two payload fields, risk_30d and expected_downtime_days_if_fail. In each scenario
the asset either fails or not, and visiting it saves: failure (0/1) x downtime days x people served.

Assumption to state wherever results are shown: a visit fully prevents the failure, so benefits are upper estimates.
Visits do not affect each other, so benefits simply add up.
"""

import copy
from collections.abc import Mapping, Sequence

import numpy as np
from civictrack_contracts.enums import CandidateKind
from civictrack_contracts.models import Candidate
from numpy.typing import NDArray

from ct_engine.coverage_plugin import CoverageProblem
from ct_engine.scenarios import generator, risk_adjusted


class PreventiveObjective:
    """Supplies `gain(S, j)` in avoided person-days without service."""

    def __init__(
        self,
        candidates: Sequence[Candidate],
        people_weight: Mapping[str, float],
        n_scenarios: int,
        seed: int,
        rho: float = 0.0,
    ) -> None:
        """people_weight: candidate id -> people served (from asset_context), already equity-weighted if wanted."""
        ordered = sorted(candidates, key=lambda c: c.candidate_id)  # input order must not change the scenarios
        risk = np.array([_payload(c, "risk_30d", upper=1.0) for c in ordered])
        days = np.array([_payload(c, "expected_downtime_days_if_fail") for c in ordered])
        people = np.array([people_weight[c.candidate_id] for c in ordered], dtype=np.float64)
        if not (np.isfinite(people) & (people >= 0)).all():
            raise ValueError("people_weight must be finite and >= 0")
        fails = generator(seed, "failure").random((len(ordered), n_scenarios)) < risk[:, None]
        self.rho = rho
        self.candidate_ids = tuple(c.candidate_id for c in ordered)
        self._index = {j: i for i, j in enumerate(self.candidate_ids)}
        self._saved: NDArray[np.float64] = fails * (days * people)[:, None]

    @property
    def n_scenarios(self) -> int:
        return int(self._saved.shape[1])

    @property
    def submodular(self) -> bool:
        return self.rho == 0

    def solo_gains(self) -> NDArray[np.float64]:
        return self._saved

    def for_scenario(self, z: int) -> "PreventiveObjective":
        single = copy.copy(self)
        single.rho = 0.0
        single._saved = self._saved[:, z : z + 1]
        return single

    def averaged(self) -> "PreventiveObjective":
        single = self.for_scenario(0)
        single._saved = self._saved.mean(axis=1, keepdims=True)
        return single

    def scenario_gain(self, selected: frozenset[str], candidate: str) -> NDArray[np.float64]:
        if candidate in selected:
            return np.zeros(self.n_scenarios)
        return np.asarray(self._saved[self._index[candidate]], dtype=np.float64)

    def gain(self, selected: frozenset[str], candidate: str) -> float:
        extra = self.scenario_gain(selected, candidate)
        if self.rho == 0:
            return float(extra.mean())
        before = self.benefit_by_scenario(sorted(selected))
        return risk_adjusted(before + extra, self.rho) - risk_adjusted(before, self.rho)

    def benefit_by_scenario(self, selected: Sequence[str]) -> NDArray[np.float64]:
        rows = sorted(self._index[j] for j in set(selected))
        return np.asarray(self._saved[rows].sum(axis=0), dtype=np.float64)

    def as_exact_problem(self) -> CoverageProblem:
        """Average benefits in the exact solver's format: each visit "covers" only its own asset."""
        n = len(self.candidate_ids)
        return CoverageProblem(
            candidate_ids=self.candidate_ids,
            link_start=np.arange(n + 1, dtype=np.int64),
            link_cell=np.arange(n, dtype=np.int64),
            link_prob=np.ones((n, 1)),
            unmet_demand=self._saved.mean(axis=1, keepdims=True),
        )


def _payload(candidate: Candidate, name: str, upper: float = float("inf")) -> float:
    if candidate.kind != CandidateKind.PREVENTIVE_VISIT:
        raise ValueError(f"{candidate.candidate_id} is a {candidate.kind}, not a preventive visit")
    if name not in candidate.payload:
        raise ValueError(f"{candidate.candidate_id}: payload is missing {name}")
    value = float(candidate.payload[name])
    if not 0 <= value <= upper or value == float("inf"):
        raise ValueError(f"{candidate.candidate_id}: {name} is out of range: {value}")
    return value
