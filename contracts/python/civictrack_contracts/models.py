"""CANONICAL DATA MODELS (Pydantic v2). These are the wire/DTO shapes shared by all members.
Rules: UTC datetimes (suffix _at or field t), meters (_m), hours (_h), rupees integer (_inr),
probabilities in [0,1] (prefix p_), IDs are UUID strings, coordinates EPSG:4326 lon,lat.
extra="forbid": unknown fields are errors, so drift is caught in CI."""
from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .enums import (
    AssetClass,
    AuditKind,
    AuditPopulation,
    BeliefObjectKind,
    CandidateKind,
    Channel,
    Classification,
    DecisionModule,
    DelayCause,
    EvidenceKind,
    FaultCode,
    ProblemKind,
    TaskKind,
    TicketState,
    VerificationAction,
    Vote,
)


class CT(BaseModel):
    model_config = ConfigDict(extra="forbid")


class GeoPoint(CT):
    lon: float = Field(ge=-180, le=180)
    lat: float = Field(ge=-90, le=90)


# ----------------------------------------------------------------- M1: registry, tickets, evidence
class AssetOut(CT):
    id: UUID
    asset_class: AssetClass
    name: str
    geom: GeoPoint
    install_date: datetime | None = None
    panchayat_id: str
    block_id: str
    source_type: str | None = None   # e.g. "borewell", "tank", "pipeline"
    source_ref: str | None = None    # id of the source (may point to a FLOW node)


class EvidenceIn(CT):
    """Exactly one of ticket_id / asset_id / edge_id / cell_id must be set."""
    client_event_id: str = Field(min_length=8, description="Idempotency key generated on device")
    kind: EvidenceKind
    ticket_id: UUID | None = None
    asset_id: UUID | None = None
    edge_id: UUID | None = None
    cell_id: str | None = None
    rater_id: UUID | None = None
    channel: Channel
    geom: GeoPoint | None = None
    gps_accuracy_m: float | None = Field(default=None, ge=0)
    t: datetime
    vote: Vote | None = None
    value: dict[str, Any] = Field(default_factory=dict)
    media_ids: list[UUID] = Field(default_factory=list)

    @model_validator(mode="after")
    def _one_target(self) -> EvidenceIn:
        n = sum(x is not None for x in (self.ticket_id, self.asset_id, self.edge_id, self.cell_id))
        if n != 1:
            raise ValueError("exactly one of ticket_id, asset_id, edge_id, cell_id is required")
        if self.kind == EvidenceKind.CITIZEN_CONFIRMATION and self.vote is None:
            raise ValueError("citizen_confirmation requires vote")
        return self


class EvidenceOut(EvidenceIn):
    id: UUID
    received_at: datetime
    integrity_weight: float = Field(ge=0, le=1, description="M1 abuse/GPS/rate checks. NOT rater reliability")
    flags: list[str] = Field(default_factory=list)  # e.g. "remote_origin", "linked_device"
    cluster_key: str | None = None                  # device/household/phone-prefix cluster for independence
    hash: str


class TicketOut(CT):
    id: UUID
    asset_id: UUID
    state: TicketState
    fault_code: FaultCode
    severity: int = Field(ge=1, le=5)
    priority: float
    opened_at: datetime
    sla_deadline: datetime
    escalation_level: int = Field(ge=0)
    delay_cause: DelayCause = DelayCause.NONE
    assigned_technician_id: UUID | None = None
    p_good: float | None = Field(default=None, ge=0, le=1, description="joined from M2 belief_states")


class SignalSampleIn(CT):
    """Web cannot read RSRP. rsrp_dbm is only filled by a native client; PWA sends proxies."""
    client_event_id: str = Field(min_length=8)
    geom: GeoPoint
    gps_accuracy_m: float | None = None
    t: datetime
    operator: str | None = None
    tech: str | None = None                       # "2g" | "3g" | "4g" | "5g"
    rsrp_dbm: float | None = Field(default=None, ge=-150, le=-30)
    bars_reported: int | None = Field(default=None, ge=0, le=4)
    rtt_ms: float | None = Field(default=None, ge=0)
    effective_type: str | None = None             # Network Information API: slow-2g|2g|3g|4g
    device_class: str = "pwa"
    consent_id: UUID
    asset_id: UUID | None = None                  # set when taken at a Water ATM


class VerificationTask(CT):
    task_id: UUID
    kind: TaskKind
    target_kind: BeliefObjectKind
    target_id: str
    geom: GeoPoint | None = None
    value_score: float = Field(ge=0, description="selection-frequency uncertainty / cost")
    cost_est_inr: int = Field(ge=0)
    created_by_decision_id: UUID | None = None
    due_at: datetime | None = None


# ----------------------------------------------------------------- M2: belief, verification, audit
class BeliefState(CT):
    """p_good = P(asset working | evidence) | P(channel clear) | P(cell has signal)."""
    object_kind: BeliefObjectKind
    object_id: str
    p_good: float = Field(ge=0, le=1)
    ci_low: float = Field(ge=0, le=1)
    ci_high: float = Field(ge=0, le=1)
    n_effective_votes: float = Field(ge=0)
    updated_at: datetime
    ledger_ref: str | None = None


class VoteIn(CT):
    rater_id: UUID
    value: Vote
    tpr: float = Field(gt=0, lt=1, description="P(says works | truly working)")
    fpr: float = Field(gt=0, lt=1, description="P(says works | truly broken)")
    cluster_key: str | None = None
    integrity_weight: float = Field(default=1.0, ge=0, le=1)
    flags: list[str] = Field(default_factory=list, description="M1 flags: tech_linked, reporter_linked, remote_origin, ...")
    t: datetime


class VerificationInput(CT):
    ticket_id: UUID
    p_claim: float = Field(gt=0, lt=1, description="technician prior, default 0.70")
    votes: list[VoteIn]
    alpha: float = Field(default=0.05, gt=0, lt=1, description="max false-close probability")
    beta: float = Field(default=0.10, gt=0, lt=1, description="max false-reopen probability")
    n_unanswered_solicitations: int = Field(default=0, ge=0)
    window_ends_at: datetime
    now: datetime


class VerificationDecision(CT):
    ticket_id: UUID
    action: VerificationAction
    p_good: float
    log_odds: float
    n_effective_votes: float
    reason: str


class SolicitationTarget(CT):
    ticket_id: UUID
    rater_id: UUID | None = None   # None => "any nearby verifier / water mitra"
    kind: str                      # original_reporter | nearby_verifier | water_mitra
    priority: float


class AuditOutcome(CT):
    audit_id: UUID
    ticket_id: UUID
    stratum: str                   # panchayat_id
    audit_kind: AuditKind
    population: AuditPopulation
    sampled_at: datetime
    audited_at: datetime | None = None
    auditor_id: UUID | None = None
    still_broken: bool | None = None   # None until audited


class AuditCertificate(CT):
    scope: str                     # "block:<id>" | "district:<id>" | "panchayat:<id>"
    population: AuditPopulation
    n_audits: int = Field(ge=0)
    n_false_closures: int = Field(ge=0)
    upper_bound: float = Field(ge=0, le=1)
    confidence: float = Field(default=0.95, gt=0, lt=1)
    method: str                    # "betting_cs" | "alpha_mart" | "clopper_pearson_fixed"
    computed_at: datetime
    ledger_ref: str | None = None


# ----------------------------------------------------------------- M3: reach, flow, decisions
class ReachabilityItem(CT):
    asset_id: UUID
    reporting_reachability: float = Field(ge=0, le=1, description="R(a)")
    below_threshold: bool
    best_fallback_channel: Channel
    nearest_signal_spot: GeoPoint | None = None
    nearest_signal_spot_distance_m: float | None = None


class Candidate(CT):
    candidate_id: str
    kind: CandidateKind
    cost_inr: int = Field(ge=0)
    group_id: str                  # block_id, used for equity
    harm: float = 0.0              # displaced households (aggregate count)
    label: str
    payload: dict[str, Any] = Field(default_factory=dict)


class DecisionRequest(CT):
    module: DecisionModule
    problem: ProblemKind
    district_id: str
    budget_inr: int = Field(ge=0)
    max_items: int | None = Field(default=None, ge=1)
    equity_lambda: float = Field(default=1.0, ge=0, le=5)
    min_benefit_share_per_block: float = Field(default=0.0, ge=0, le=1)
    harm_cap: float | None = None
    n_scenarios: int = Field(default=100, ge=10, le=2000)
    risk_rho: float = Field(default=0.0, ge=0, le=1)
    objective_variant: str = "people_and_facilities"  # or "village_count" (demo toggle)
    seed: int = 42


class ActionResult(CT):
    candidate_id: str
    label: str
    cost_inr: int
    group_id: str
    expected_gain: float
    p10_gain: float
    selection_frequency: float = Field(ge=0, le=1)
    classification: Classification


class BaselineResult(CT):
    name: str                      # random | largest_first | nearest_first | centrality | catchment_rank | exact_ilp
    expected_gain: float


class DataVersionRef(CT):
    dataset: str
    version: str
    sha256: str


class DecisionCard(CT):
    decision_id: UUID
    request: DecisionRequest
    actions: list[ActionResult]
    expected_benefit: float
    p10_benefit: float
    cost_inr: int
    harm: float = 0.0
    equity_by_block: dict[str, float]
    evidence_confidence: float = Field(ge=0, le=1)
    baselines: list[BaselineResult]
    greedy_vs_exact_gap: float | None = None
    pending_verification: list[VerificationTask] = Field(default_factory=list)
    data_versions: list[DataVersionRef]
    ledger_ref: str
    created_at: datetime
    disclaimer: str = "Decision support only. Officials review; displacement estimates must be field-checked."


# ----------------------------------------------------------------- M1: ledger (shared infrastructure)
class LedgerEntry(CT):
    seq: int
    kind: str                      # decision_card | audit_certificate | ticket_closure | data_version | ...
    ref_id: str
    payload_hash: str              # sha256 hex of the exact stored payload bytes
    prev_hash: str                 # "0"*64 for genesis
    hash: str                      # sha256(prev_hash + "|" + kind + "|" + ref_id + "|" + payload_hash)
    created_at: datetime
