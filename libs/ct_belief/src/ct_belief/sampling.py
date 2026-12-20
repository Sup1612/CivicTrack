"""OWNER: M2. Implements BeliefSampler. Mean-preserving Beta: p_k ~ Beta(p*kappa, (1-p)*kappa), kappa = n_eff + 2.
(E[p_k] = p exactly, so scenario worlds are unbiased even with little evidence; variance shrinks as evidence grows.)"""
from __future__ import annotations

from collections.abc import Sequence

import numpy as np
from civictrack_contracts.models import BeliefState
from scipy.special import ndtr


def beta_params(p: float, n_eff: float) -> tuple[float, float]:
    p = min(max(p, 1e-3), 1 - 1e-3)
    kappa = max(n_eff, 0.0) + 2.0
    return p * kappa, (1 - p) * kappa


def draw(beliefs: Sequence[BeliefState], n: int, seed: int, *,
         correlation_groups: Sequence[int] | None = None, rho: float = 0.5) -> np.ndarray:
    """bool array (n, K): True = object in good state in that scenario. Deterministic for a fixed seed.
    correlation_groups[k] = group id (objects in a group share a latent Gaussian factor with correlation rho)."""
    k = len(beliefs)
    rng = np.random.default_rng(seed)
    if k == 0:
        return np.zeros((n, 0), dtype=bool)
    ab = np.array([beta_params(b.p_good, b.n_effective_votes) for b in beliefs])
    p = rng.beta(ab[:, 0], ab[:, 1], size=(n, k))
    if correlation_groups is None:
        u = rng.random((n, k))
    else:
        groups = np.asarray(correlation_groups)
        uniq, inv = np.unique(groups, return_inverse=True)
        g = rng.standard_normal((n, len(uniq)))[:, inv]
        e = rng.standard_normal((n, k))
        u = ndtr(np.sqrt(rho) * g + np.sqrt(1 - rho) * e)
    return u < p


class Sampler:
    def draw(self, beliefs: Sequence[BeliefState], n: int, seed: int) -> np.ndarray:
        return draw(beliefs, n, seed)
