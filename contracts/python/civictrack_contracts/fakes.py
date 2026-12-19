"""Trivial in-memory fakes so every member can integrate on day 1. Replace usage, never edit semantics silently."""

from __future__ import annotations

import math
from datetime import UTC, datetime
from uuid import uuid4

from .enums import AuditPopulation, Classification, VerificationAction, Vote
from .models import (
    ActionResult,
    AuditCertificate,
    BaselineResult,
    DecisionCard,
    DecisionRequest,
    LedgerEntry,
    SolicitationTarget,
    VerificationDecision,
    VerificationInput,
)

NOW = lambda: datetime.now(UTC)  # noqa: E731


class FakeVerificationEngine:
    def evaluate(self, inp: VerificationInput) -> VerificationDecision:
        works = sum(v.value == Vote.WORKS for v in inp.votes)
        broken = len(inp.votes) - works
        act = (
            VerificationAction.CLOSE_VERIFIED
            if works >= 2 and broken == 0
            else VerificationAction.REOPEN_ESCALATE
            if broken >= 2
            else VerificationAction.REQUEST_MORE
        )
        return VerificationDecision(
            ticket_id=inp.ticket_id,
            action=act,
            p_good=0.5,
            log_odds=0.0,
            n_effective_votes=float(len(inp.votes)),
            reason="fake",
        )

    def rank_solicitation(self, ticket_id, posterior_width, reporters, nearby_verifiers):
        return [
            SolicitationTarget(ticket_id=ticket_id, rater_id=r, kind="original_reporter", priority=1.0)
            for r in reporters
        ]


class FakeAuditService:
    def sample(self, closed_by_stratum, n_per_stratum, seed):
        return [t for ids in closed_by_stratum.values() for t in ids[:n_per_stratum]]

    def certificate(self, outcomes, scope, population=AuditPopulation.ALL_CLOSURES, confidence=0.95):
        done = [o for o in outcomes if o.still_broken is not None]
        k = sum(bool(o.still_broken) for o in done)
        n = len(done)
        ub = (
            1.0 if n == 0 else min(1.0, k / n + math.sqrt(math.log(1 / (1 - confidence)) / (2 * n)))
        )  # Hoeffding, FAKE
        return AuditCertificate(
            scope=scope,
            population=population,
            n_audits=n,
            n_false_closures=k,
            upper_bound=ub,
            confidence=confidence,
            method="clopper_pearson_fixed",
            computed_at=NOW(),
        )


class FakeOptimiser:
    def run(self, req: DecisionRequest, candidates, world=None) -> DecisionCard:
        chosen, spent = [], 0
        for c in sorted(candidates, key=lambda c: c.cost_inr):
            if spent + c.cost_inr <= req.budget_inr:
                chosen.append(c)
                spent += c.cost_inr
        acts = [
            ActionResult(
                candidate_id=c.candidate_id,
                label=c.label,
                cost_inr=c.cost_inr,
                group_id=c.group_id,
                expected_gain=1.0,
                p10_gain=0.5,
                selection_frequency=1.0,
                classification=Classification.NO_REGRET,
            )
            for c in chosen
        ]
        return DecisionCard(
            decision_id=uuid4(),
            request=req,
            actions=acts,
            expected_benefit=float(len(acts)),
            p10_benefit=0.5 * len(acts),
            cost_inr=spent,
            equity_by_block={},
            evidence_confidence=0.5,
            baselines=[BaselineResult(name="random", expected_gain=0.5 * len(acts))],
            data_versions=[],
            ledger_ref="fake:0",
            created_at=NOW(),
        )


class FakeLedger:
    def __init__(self) -> None:
        self.entries: list[LedgerEntry] = []

    async def append(self, kind, ref_id, payload):
        import hashlib
        import json

        prev = self.entries[-1].hash if self.entries else "0" * 64
        pb = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
        ph = hashlib.sha256(pb).hexdigest()
        h = hashlib.sha256(f"{prev}|{kind}|{ref_id}|{ph}".encode()).hexdigest()
        e = LedgerEntry(
            seq=len(self.entries),
            kind=kind,
            ref_id=ref_id,
            payload_hash=ph,
            prev_hash=prev,
            hash=h,
            created_at=NOW(),
        )
        self.entries.append(e)
        return e

    async def verify_chain(self, start_seq=0, end_seq=None):
        return True
