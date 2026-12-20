"""OWNER: M2. Numerically safe helpers (never overflow, never return exactly 0 or 1)."""
from __future__ import annotations

import math

from scipy.special import expit

EPS = 1e-9


def clamp_prob(p: float, eps: float = EPS) -> float:
    return min(max(p, eps), 1.0 - eps)


def logit(p: float) -> float:
    p = clamp_prob(p)
    return math.log(p) - math.log1p(-p)


def sigmoid(x: float) -> float:
    return float(expit(x))


def llr(vote_works: bool, tpr: float, fpr: float) -> float:
    """log P(v|working) / P(v|broken). tpr = P(says works|working), fpr = P(says works|broken)."""
    tpr, fpr = clamp_prob(tpr, 1e-6), clamp_prob(fpr, 1e-6)
    if vote_works:
        return math.log(tpr) - math.log(fpr)
    return math.log1p(-tpr) - math.log1p(-fpr)
