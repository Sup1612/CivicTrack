"""OWNER: M2. Audit sampling + anytime-valid upper confidence bound on the false-closure rate.

Betting confidence sequence (Waudby-Smith & Ramdas 2024, predictable plug-in; Stark's ALPHA is the alternative [VERIFY]).
X_i in {0,1} = closure i found still broken at audit. Test H0: mu >= m with the nonnegative supermartingale
    K_t(m) = prod_i (1 - lambda_i (X_i - m)),  0 <= lambda_i <= c/(1-m)      (E[1 - lambda (X-m)] <= 1 when mu >= m)
Reject when K_t(m) >= 1/alpha.  U_t = inf{m : rejected};  report the running minimum min_{s<=t} U_s (anytime-valid).
lambda_i is predictable (uses X_1..X_{i-1} only):
    lambda_i = min( sqrt(2 ln(1/alpha) / (sigma2_{i-1} * i * ln(1+i))), c/(1-m) ),   sigma2 = running variance (regularised)
Only AuditKind.RANDOM outcomes may be used. n = 0 => bound 1.0.
"""
from __future__ import annotations

import math
import secrets
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from uuid import UUID

import numpy as np
from civictrack_contracts.enums import AuditKind, AuditPopulation
from civictrack_contracts.models import AuditCertificate, AuditOutcome
from scipy.stats import beta as _beta

_GRID = np.unique(np.concatenate([np.linspace(1e-4, 0.1, 1000), np.linspace(0.1, 1.0, 900)]))
C_CLIP = 0.5


def bound_sequence(xs: Sequence[float], confidence: float = 0.95, c: float = C_CLIP) -> np.ndarray:
    """Running-min upper bound after each audit. Output length == len(xs); monotone non-increasing."""
    alpha = 1.0 - confidence
    thresh = math.log(1.0 / alpha)
    logk = np.zeros_like(_GRID)
    with np.errstate(divide="ignore"):
        cap = c / (1.0 - _GRID)          # +inf at m = 1 (harmless: factor stays >= 1 there)
    best = 1.0
    out = np.empty(len(xs))
    sum_x = 0.0
    sum_sq = 0.0          # sum (x_j - mu_hat_j)^2
    var_prev = 0.25       # sigma2_0
    for i, x in enumerate(xs, start=1):
        lam = np.minimum(math.sqrt(2.0 * thresh / (max(var_prev, 1e-3) * i * math.log(1.0 + i))), cap)
        logk += np.log(np.maximum(1.0 - lam * (x - _GRID), 1e-300))
        rej = logk >= thresh
        if rej.any():
            best = min(best, float(_GRID[np.argmax(rej)]))
        out[i - 1] = best
        sum_x += x
        mu_hat = (0.5 + sum_x) / (i + 1)
        sum_sq += (x - mu_hat) ** 2
        var_prev = (0.25 + sum_sq) / (i + 1)
    return out


def upper_bound(n_audits: int, n_false: int, confidence: float = 0.95) -> float:
    """Reference bound for display/README: canonical ordering 'false first' (the order is irrelevant to validity;
    real certificates use chronological order)."""
    if n_audits <= 0:
        return 1.0
    if not 0 <= n_false <= n_audits:
        raise ValueError("n_false must be within [0, n_audits]")
    xs = [1.0] * n_false + [0.0] * (n_audits - n_false)
    return float(bound_sequence(xs, confidence)[-1])


def clopper_pearson_upper(n_audits: int, n_false: int, confidence: float = 0.95) -> float:
    """Exact FIXED-n one-sided bound (not anytime-valid): for comparison plots only."""
    if n_audits <= 0 or n_false >= n_audits:
        return 1.0
    return float(_beta.ppf(confidence, n_false + 1, n_audits - n_false))


def new_seed() -> int:
    """Seed chosen by `secrets`; the caller MUST append it to the ledger BEFORE sampling (verifiable sampling)."""
    return secrets.randbits(63)


def sample(closed_by_stratum: Mapping[str, Sequence[UUID]], n_per_stratum: int, seed: int) -> list[UUID]:
    """Uniform random without replacement inside each stratum (panchayat). Deterministic for a fixed seed."""
    rng = np.random.default_rng(seed)
    chosen: list[UUID] = []
    for stratum in sorted(closed_by_stratum):
        ids = sorted(closed_by_stratum[stratum], key=str)
        k = min(n_per_stratum, len(ids))
        if k > 0:
            idx = rng.choice(len(ids), size=k, replace=False)
            chosen.extend(ids[i] for i in sorted(idx))
    return chosen


def sample_fraction(closed_by_stratum: Mapping[str, Sequence[UUID]], seed: int, fraction: float = 0.10,
                    minimum: int = 3) -> list[UUID]:
    """Same sampling fraction pi in every stratum (self-weighting design => plain Bernoulli bound is valid)."""
    rng = np.random.default_rng(seed)
    chosen: list[UUID] = []
    for stratum in sorted(closed_by_stratum):
        ids = sorted(closed_by_stratum[stratum], key=str)
        k = min(len(ids), max(minimum, math.ceil(fraction * len(ids))))
        if k > 0:
            idx = rng.choice(len(ids), size=k, replace=False)
            chosen.extend(ids[i] for i in sorted(idx))
    return chosen


def bernoulli_select(seed: int, ticket_ids: Sequence[UUID], fraction: float) -> list[UUID]:
    """Production sampler: each closure is audited independently with probability `fraction` (self-weighting, stateless,
    equal probability in EVERY stratum). Verifiable: inclusion = H(seed, ticket_id) < fraction, seed is on the ledger first."""
    import hashlib
    out = []
    for t in sorted(ticket_ids, key=str):
        u = int.from_bytes(hashlib.sha256(f"{seed}:{t}".encode()).digest()[:8], "big") / 2**64
        if u < fraction:
            out.append(t)
    return out


def _eligible(o: AuditOutcome, population: AuditPopulation) -> bool:
    if o.audit_kind != AuditKind.RANDOM or o.still_broken is None:
        return False
    if population == AuditPopulation.ALL_CLOSURES:
        return True
    return o.population == population


def certificate(outcomes: Sequence[AuditOutcome], scope: str,
                population: AuditPopulation = AuditPopulation.ALL_CLOSURES, confidence: float = 0.95) -> AuditCertificate:
    use = sorted((o for o in outcomes if _eligible(o, population)),
                 key=lambda o: (o.audited_at or o.sampled_at, str(o.audit_id)))
    xs = [1.0 if o.still_broken else 0.0 for o in use]
    ub = float(bound_sequence(xs, confidence)[-1]) if xs else 1.0
    return AuditCertificate(scope=scope, population=population, n_audits=len(xs), n_false_closures=int(sum(xs)),
                            upper_bound=ub, confidence=confidence, method="betting_cs",
                            computed_at=datetime.now(UTC))


class AuditServiceImpl:
    """Implements civictrack_contracts.interfaces.AuditService."""

    def sample(self, closed_by_stratum: dict[str, list[UUID]], n_per_stratum: int, seed: int) -> list[UUID]:
        return sample(closed_by_stratum, n_per_stratum, seed)

    def certificate(self, outcomes: Sequence[AuditOutcome], scope: str,
                    population: AuditPopulation = AuditPopulation.ALL_CLOSURES, confidence: float = 0.95) -> AuditCertificate:
        return certificate(outcomes, scope, population, confidence)


def bound_sequence_batch(x: np.ndarray, confidence: float = 0.95, c: float = C_CLIP, grid: np.ndarray | None = None) -> np.ndarray:
    """Vectorised over runs. x: (R, T) array of 0/1. Returns running-min bounds (R, T). Same maths as bound_sequence."""
    g = _GRID if grid is None else grid
    x = np.asarray(x, dtype=float)
    r, t = x.shape
    alpha = 1.0 - confidence
    thresh = math.log(1.0 / alpha)
    logk = np.zeros((r, len(g)))
    with np.errstate(divide="ignore"):
        cap = (c / (1.0 - g))[None, :]
    best = np.ones(r)
    out = np.empty((r, t))
    sum_x = np.zeros(r); sum_sq = np.zeros(r); var_prev = np.full(r, 0.25)
    for i in range(1, t + 1):
        xi = x[:, i - 1]
        lam = np.minimum((math.sqrt(2.0 * thresh / (i * math.log(1.0 + i))) / np.sqrt(np.maximum(var_prev, 1e-3)))[:, None], cap)
        logk += np.log(np.maximum(1.0 - lam * (xi[:, None] - g[None, :]), 1e-300))
        rej = logk >= thresh
        first = np.where(rej.any(axis=1), g[np.argmax(rej, axis=1)], 1.0)
        best = np.minimum(best, first)
        out[:, i - 1] = best
        sum_x += xi
        mu_hat = (0.5 + sum_x) / (i + 1)
        sum_sq += (xi - mu_hat) ** 2
        var_prev = (0.25 + sum_sq) / (i + 1)
    return out
