"""OWNER: M3. Seeded randomness and risk summaries shared by every scenario plug-in.

A scenario is one sampled possible world. Each random input (demand, beliefs, propagation, ...) has its own named
stream, so adding a new input later does not change the numbers drawn for the existing ones.
"""

import hashlib
import math
from collections.abc import Sequence
from typing import Protocol

import numpy as np
from civictrack_contracts.interfaces import BeliefSampler
from civictrack_contracts.models import BeliefState
from numpy.typing import NDArray

TAIL = 0.10
"""Share of worst scenarios averaged by CVaR. Chosen to match the Decision Card's p10; the spec gives no level."""


class Objective(Protocol):
    """What a module (towers, visits, cascades) must offer so the shared engine can optimise it."""

    @property
    def candidate_ids(self) -> tuple[str, ...]: ...
    @property
    def n_scenarios(self) -> int: ...
    @property
    def rho(self) -> float: ...
    @property
    def submodular(self) -> bool:
        """True if gains can only shrink as the selection grows. Allows faster search."""

    def scenario_gain(self, selected: frozenset[str], candidate: str) -> NDArray[np.float64]:
        """F_z(S + j) - F_z(S) for every scenario z."""

    def gain(self, selected: frozenset[str], candidate: str) -> float:
        """The same, reduced to one risk-adjusted number for the optimiser."""

    def benefit_by_scenario(self, selected: Sequence[str]) -> NDArray[np.float64]: ...
    def solo_gains(self) -> NDArray[np.float64]:
        """scenario_gain from the empty set for all candidates, shape (n_candidates, n_scenarios)."""

    def for_scenario(self, z: int) -> "Objective":
        """The same objective as if scenario z were certain."""

    def averaged(self) -> "Objective":
        """A one-scenario stand-in built from average inputs. Much faster, used only to suggest selections."""


def derived_seed(seed: int, stream: str) -> int:
    """A stable seed for one named stream. Python's own hash() is avoided because it changes between runs."""
    return int.from_bytes(hashlib.sha256(f"{seed}|{stream}".encode()).digest()[:4])


def generator(seed: int, stream: str) -> np.random.Generator:
    return np.random.Generator(np.random.PCG64(derived_seed(seed, stream)))


def demand_multipliers(
    seed: int, n_cells: int, n_scenarios: int, sigma: float = 0.10
) -> NDArray[np.float64]:
    """Lognormal demand uncertainty with mean 1, shape (n_cells, n_scenarios)."""
    draws = generator(seed, "demand").standard_normal((n_cells, n_scenarios))
    return np.asarray(np.exp(sigma * draws - sigma**2 / 2), dtype=np.float64)


def belief_draws(
    sampler: BeliefSampler, beliefs: Sequence[BeliefState], n_scenarios: int, seed: int
) -> NDArray[np.bool_]:
    """Draw good/bad states through M2's sampler, shape (n_scenarios, len(beliefs)), and check its output."""
    drawn = np.asarray(sampler.draw(beliefs, n_scenarios, derived_seed(seed, "belief")))
    if drawn.shape != (n_scenarios, len(beliefs)) or drawn.dtype != np.bool_:
        raise ValueError(
            f"BeliefSampler must return bool ({n_scenarios}, {len(beliefs)}), got {drawn.dtype} {drawn.shape}"
        )
    return drawn


def p10(benefit: NDArray[np.floating]) -> float:
    """Benefit exceeded in about 90% of scenarios."""
    return float(np.quantile(benefit, 0.10))


def cvar_loss(benefit: NDArray[np.floating], tail: float = TAIL) -> float:
    """CVaR of the loss (-benefit): minus the average benefit over the worst `tail` share of scenarios."""
    if not 0 < tail <= 1:
        raise ValueError("tail must be in (0, 1]")
    count = max(1, math.ceil(round(tail * benefit.size, 9)))
    return -float(np.partition(benefit, count - 1)[:count].mean())


def risk_adjusted(benefit: NDArray[np.floating], rho: float = 0.0) -> float:
    """E[benefit] - rho * CVaR[-benefit]. rho = 0 is the plain average."""
    expected = float(benefit.mean())
    return expected if rho == 0 else expected - rho * cvar_loss(benefit)
