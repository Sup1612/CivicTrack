"""OWNER: M2. Generic belief update shared by assets, flow edges and cells (p_good = P(object in good state))."""
from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import datetime

from civictrack_contracts.enums import BeliefObjectKind
from civictrack_contracts.models import BeliefState, VoteIn
from scipy.stats import beta as _beta

from ._math import clamp_prob, sigmoid
from .sampling import beta_params
from .verification import combine_votes


def credible_interval(p: float, n_eff: float, level: float = 0.95) -> tuple[float, float]:
    a, b = beta_params(p, n_eff)
    lo, hi = _beta.ppf([(1 - level) / 2, 1 - (1 - level) / 2], a, b)
    return float(lo), float(hi)


def decay_prior(p_last: float, hazard_per_day: float, days: float) -> float:
    """P(still good) after `days` without news, given a per-day failure hazard."""
    return min(max(p_last * math.exp(-max(hazard_per_day, 0.0) * max(days, 0.0)), 1e-3), 1 - 1e-3)


def update_belief(kind: BeliefObjectKind, object_id: str, prior_p: float, votes: Sequence[VoteIn], now: datetime,
                  prior_n_eff: float = 0.0, n_unanswered: int = 0, ledger_ref: str | None = None) -> BeliefState:
    c = combine_votes(prior_p, votes, n_unanswered)
    p = clamp_prob(sigmoid(c.log_odds), 1e-12)
    n_eff = c.n_effective_votes + prior_n_eff
    lo, hi = credible_interval(p, n_eff)
    return BeliefState(object_kind=kind, object_id=object_id, p_good=p, ci_low=lo, ci_high=hi,
                       n_effective_votes=n_eff, updated_at=now, ledger_ref=ledger_ref)


def material_change(old: BeliefState | None, new: BeliefState, delta: float = 0.05) -> bool:
    """Publish belief.updated when |dp| >= 0.05 or the CI crosses 0.5 (spec 5.1)."""
    if old is None:
        return True
    crossed = (old.ci_low <= 0.5 <= old.ci_high) != (new.ci_low <= 0.5 <= new.ci_high)
    return abs(new.p_good - old.p_good) >= delta or crossed
