"""OWNER: M2. Sequential verification of a claimed repair (spec: docs/members/MEMBER_2_*.md section 5.2).

    L0 = logit(p_claim)
    effective votes: one per cluster_key (mean of weighted LLRs inside the cluster)
    L  = L0 + sum_c mean_{i in c}(integrity_weight_i * flag_factor_i * LLR_i)  + silence_llr * min(n_unanswered, cap)
    close   if sigmoid(L) >= 1 - alpha and n_effective_votes >= min_votes
    reopen  if sigmoid(L) <= beta
    else    request more

NOTE (honesty): P(broken | closed) <= alpha holds only if the reliabilities are right. The audit certificate
(audit.py) is the model-free check; never present the posterior as a guarantee.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from civictrack_contracts.enums import VerificationAction, Vote
from civictrack_contracts.models import SolicitationTarget, VerificationDecision, VerificationInput, VoteIn

from ._math import clamp_prob, llr, logit, sigmoid
from .config import VerificationConfig, verification_config


@dataclass(frozen=True)
class Combined:
    log_odds: float
    n_effective_votes: float
    n_clusters: int


def vote_factor(v: VoteIn, cfg: VerificationConfig) -> float:
    f = v.integrity_weight
    for flag in v.flags:
        f *= cfg.flag_factors.get(flag, 1.0)
    return f


def combine_votes(prior_p: float, votes: Sequence[VoteIn], n_unanswered: int = 0,
                  cfg: VerificationConfig | None = None) -> Combined:
    """Shared by ticket verification and by asset/edge/cell belief updates."""
    cfg = cfg or verification_config()
    clusters: dict[str, list[VoteIn]] = defaultdict(list)
    for v in votes:
        clusters[v.cluster_key if v.cluster_key else f"rater:{v.rater_id}"].append(v)
    total = logit(prior_p)
    n_eff = 0.0
    for members in clusters.values():
        terms = [vote_factor(v, cfg) * llr(v.value == Vote.WORKS, v.tpr, v.fpr) for v in members]
        total += sum(terms) / len(terms)
        n_eff += sum(vote_factor(v, cfg) for v in members) / len(members)
    total += cfg.silence_llr * min(max(n_unanswered, 0), cfg.silence_cap)
    return Combined(log_odds=total, n_effective_votes=n_eff, n_clusters=len(clusters))


def decide(p_good: float, n_eff: float, alpha: float, beta: float, min_votes: float) -> VerificationAction:
    if p_good >= 1 - alpha and n_eff >= min_votes:
        return VerificationAction.CLOSE_VERIFIED
    if p_good <= beta:
        return VerificationAction.REOPEN_ESCALATE
    return VerificationAction.REQUEST_MORE


def evaluate(inp: VerificationInput) -> VerificationDecision:
    cfg = verification_config()
    c = combine_votes(inp.p_claim, inp.votes, inp.n_unanswered_solicitations, cfg)
    p = clamp_prob(sigmoid(c.log_odds), 1e-12)   # never exactly 0/1
    action = decide(p, c.n_effective_votes, inp.alpha, inp.beta, cfg.min_votes)
    reason = (f"{action.value}: p_good={p:.4f}, L={c.log_odds:.3f}, effective_votes={c.n_effective_votes:.2f} "
              f"(clusters={c.n_clusters}), alpha={inp.alpha}, beta={inp.beta}")
    return VerificationDecision(ticket_id=inp.ticket_id, action=action, p_good=p, log_odds=c.log_odds,
                                n_effective_votes=c.n_effective_votes, reason=reason)


def technician_p_claim(verified_ok: int, n_claims: int, cfg: VerificationConfig | None = None) -> float:
    """Beta(7,3) shrinkage on the technician's *verified* history. n_claims counts verified outcomes only."""
    cfg = cfg or verification_config()
    return (cfg.claim_prior_a + verified_ok) / (cfg.claim_prior_a + cfg.claim_prior_b + n_claims)


def rank_solicitation(ticket_id: UUID, posterior_width: float, reporters: Sequence[UUID],
                      nearby_verifiers: Sequence[UUID], *, response_rates: dict[str, float] | None = None,
                      seen_clusters: set[str] | None = None, cluster_of: dict[UUID, str] | None = None,
                      top_k: int = 3, include_water_mitra: bool = True) -> list[SolicitationTarget]:
    """priority = posterior_width * P(respond) * independence_gain; return top_k (M1 throttles delivery)."""
    rr = {"original_reporter": 0.70, "nearby_verifier": 0.25, "water_mitra": 0.55}
    rr.update(response_rates or {})
    seen = seen_clusters or set()
    cof = cluster_of or {}

    def gain(rid: UUID) -> float:
        c = cof.get(rid)
        return 0.2 if (c is not None and c in seen) else 1.0

    out: list[SolicitationTarget] = []
    for r in reporters:
        out.append(SolicitationTarget(ticket_id=ticket_id, rater_id=r, kind="original_reporter",
                                      priority=posterior_width * rr["original_reporter"] * gain(r)))
    for r in nearby_verifiers:
        out.append(SolicitationTarget(ticket_id=ticket_id, rater_id=r, kind="nearby_verifier",
                                      priority=posterior_width * rr["nearby_verifier"] * gain(r)))
    if include_water_mitra:
        out.append(SolicitationTarget(ticket_id=ticket_id, rater_id=None, kind="water_mitra",
                                      priority=posterior_width * rr["water_mitra"]))
    out.sort(key=lambda t: (-t.priority, t.kind, str(t.rater_id)))
    return out[:top_k]


class Engine:
    """Implements civictrack_contracts.interfaces.VerificationEngine."""

    def evaluate(self, inp: VerificationInput) -> VerificationDecision:
        return evaluate(inp)

    def rank_solicitation(self, ticket_id: UUID, posterior_width: float, reporters: Sequence[UUID],
                          nearby_verifiers: Sequence[UUID]) -> list[SolicitationTarget]:
        return rank_solicitation(ticket_id, posterior_width, reporters, nearby_verifiers)
