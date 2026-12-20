"""CANONICAL ENUMS. Single source of truth for every string value shared between members.
Change only via a Contract PR (see docs/02_CONTRACTS.md section 9)."""
from enum import StrEnum


class Member(StrEnum):
    M1 = "m1"  # Platform, Registry and Ticket Operations
    M2 = "m2"  # Belief, Verification and Audit Intelligence
    M3 = "m3"  # Spatial Intelligence and Decision Engine
    M4 = "m4"  # Experience: web, PWA, design system


class AssetClass(StrEnum):
    WATER_ATM = "water_atm"
    HANDPUMP = "handpump"
    STREETLIGHT = "streetlight"
    TOILET = "toilet"


class Role(StrEnum):
    CITIZEN = "citizen"
    WATER_MITRA = "water_mitra"
    TECHNICIAN = "technician"
    DISPATCHER = "dispatcher"
    PANCHAYAT_OFFICER = "panchayat_officer"
    DISTRICT_OFFICER = "district_officer"
    AUDITOR = "auditor"
    ADMIN = "admin"


class TicketState(StrEnum):
    # REASSIGNED is an EVENT (ticket.reassigned), NOT a state. Ticket stays ASSIGNED.
    REPORTED = "REPORTED"
    TRIAGED = "TRIAGED"
    ASSIGNED = "ASSIGNED"
    IN_REPAIR = "IN_REPAIR"
    CLAIMED_FIXED = "CLAIMED_FIXED"
    VERIFYING = "VERIFYING"
    VERIFIED_CLOSED = "VERIFIED_CLOSED"
    REOPENED = "REOPENED"
    UNVERIFIED_CLOSED = "UNVERIFIED_CLOSED"


class FaultCode(StrEnum):
    PUMP_FAILURE = "PUMP_FAILURE"
    POWER_FAILURE = "POWER_FAILURE"
    PAYMENT_MODULE = "PAYMENT_MODULE"
    FILTER_RO = "FILTER_RO"
    SOURCE_DRY = "SOURCE_DRY"
    LEAK = "LEAK"
    VANDALISM = "VANDALISM"
    OTHER = "OTHER"


class DelayCause(StrEnum):
    NONE = "none"
    PARTS = "parts"
    BUDGET = "budget"
    ACCESS = "access"
    POWER = "power"
    TECHNICIAN = "technician"


class Channel(StrEnum):
    QR_PWA = "qr_pwa"
    IVR = "ivr"
    SMS = "sms"
    PANCHAYAT_CONSOLE = "panchayat_console"
    API = "api"


class EvidenceKind(StrEnum):
    CITIZEN_REPORT = "citizen_report"
    CITIZEN_CONFIRMATION = "citizen_confirmation"  # a vote (works | broken)
    TECHNICIAN_PROOF = "technician_proof"
    SIGNAL_SAMPLE = "signal_sample"  # stored in signal_samples (M3) AND mirrored as evidence row (M1)
    VOLUNTEER_PHOTO = "volunteer_photo"
    SATELLITE_CHANGE = "satellite_change"
    OFFICIAL_RECORD = "official_record"


class Vote(StrEnum):
    WORKS = "works"
    BROKEN = "broken"


class BeliefObjectKind(StrEnum):
    ASSET = "asset"
    EDGE = "edge"
    CELL = "cell"


class VerificationAction(StrEnum):
    CLOSE_VERIFIED = "close_verified"
    REOPEN_ESCALATE = "reopen_escalate"
    REQUEST_MORE = "request_more"


class DecisionModule(StrEnum):
    CARE = "care"
    FLOW = "flow"
    REACH = "reach"


class ProblemKind(StrEnum):
    PREVENTIVE_VISITS = "preventive_visits"
    TOWER_SITING = "tower_siting"
    CASCADE_REPAIRS = "cascade_repairs"


class CandidateKind(StrEnum):
    PREVENTIVE_VISIT = "preventive_visit"
    TOWER_SITE = "tower_site"
    CULVERT_BUNDLE = "culvert_bundle"


class AuditKind(StrEnum):
    RANDOM = "random"      # counts toward the certificate
    TARGETED = "targeted"  # NEVER counts toward the certificate


class AuditPopulation(StrEnum):
    ALL_CLOSURES = "all_closures"
    VERIFIED_CLOSURES = "verified_closures"
    UNVERIFIED_CLOSURES = "unverified_closures"


class TaskKind(StrEnum):
    SIGNAL_CHECK = "signal_check"
    CULVERT_PHOTO = "culvert_photo"
    ASSET_RECHECK = "asset_recheck"
    CLOSURE_AUDIT = "closure_audit"  # created by M2 audit sampler only


class Classification(StrEnum):
    NO_REGRET = "no_regret"  # selection_frequency >= 0.80
    BET = "bet"              # 0.20 <= selection_frequency < 0.80
    MARGINAL = "marginal"    # selection_frequency < 0.20
