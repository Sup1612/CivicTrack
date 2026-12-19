"""CALL-SIDE CONTRACTS between members (typing.Protocol). Code against these, not against another member's internals.
Every Protocol has a Fake in fakes.py so nobody is ever blocked waiting for a teammate."""
from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, Any, Protocol
from uuid import UUID

from .enums import AuditPopulation
from .models import (
    AuditCertificate,
    AuditOutcome,
    BeliefState,
    Candidate,
    DecisionCard,
    DecisionRequest,
    LedgerEntry,
    SolicitationTarget,
    VerificationDecision,
    VerificationInput,
    VerificationTask,
)

if TYPE_CHECKING:  # keep contracts numpy-free
    import numpy as np


class VerificationEngine(Protocol):  # implemented by M2 (libs/ct_belief), called by M2 consumer, mocked by M1
    def evaluate(self, inp: VerificationInput) -> VerificationDecision: ...
    def rank_solicitation(self, ticket_id: UUID, posterior_width: float,
                          reporters: Sequence[UUID], nearby_verifiers: Sequence[UUID]) -> list[SolicitationTarget]: ...


class BeliefSampler(Protocol):  # implemented by M2, CALLED BY M3 to draw scenarios
    def draw(self, beliefs: Sequence[BeliefState], n: int, seed: int) -> np.ndarray:
        """Return bool array shape (n, len(beliefs)): True = object in good state in that scenario."""


class AuditService(Protocol):  # implemented by M2
    def sample(self, closed_by_stratum: dict[str, list[UUID]], n_per_stratum: int, seed: int) -> list[UUID]: ...
    def certificate(self, outcomes: Sequence[AuditOutcome], scope: str,
                    population: AuditPopulation, confidence: float = 0.95) -> AuditCertificate: ...


class Optimiser(Protocol):  # implemented by M3 (libs/ct_engine)
    def run(self, req: DecisionRequest, candidates: Sequence[Candidate], world: Any) -> DecisionCard: ...


class Ledger(Protocol):  # implemented by M1 (services/api/app/core/ledger.py), CALLED BY M2 and M3
    async def append(self, kind: str, ref_id: str, payload: dict[str, Any]) -> LedgerEntry: ...
    async def verify_chain(self, start_seq: int = 0, end_seq: int | None = None) -> bool: ...


class VoiRanker(Protocol):  # implemented by M3
    def rank_tasks(self, card: DecisionCard, unit_cost_inr: dict[str, int]) -> list[VerificationTask]: ...


class SyntheticWorldBuilder(Protocol):  # implemented by M2 (libs/ct_synth)
    def generate(self, seed: int, config: dict[str, Any], out_dir: str) -> str:
        """Write the bundle layout from docs/02_CONTRACTS.md section 7; return out_dir."""
