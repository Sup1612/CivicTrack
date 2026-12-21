"""OWNER: M2. Evidence -> vote mapping. 'works' = good state of the object (working / clear / has signal)."""
from __future__ import annotations

from typing import Any

from civictrack_contracts.enums import EvidenceKind, Vote
from civictrack_contracts.models import SignalSampleIn

from .config import evidence_map_config


def sample_to_vote(s: SignalSampleIn) -> Vote:
    """Signal sample -> works/broken. PWA proxies are used when RSRP is absent (browsers cannot read it)."""
    c = evidence_map_config()["signal_sample"]
    if s.rsrp_dbm is not None:
        return Vote.WORKS if s.rsrp_dbm >= c["rsrp_dbm_min"] else Vote.BROKEN
    if s.bars_reported is not None and s.bars_reported >= c["bars_min"]:
        return Vote.WORKS
    if s.effective_type in c["good_effective_types"] and s.rtt_ms is not None and s.rtt_ms <= c["rtt_ms_max"]:
        return Vote.WORKS
    return Vote.BROKEN


def evidence_to_vote(kind: EvidenceKind, vote: Vote | None, value: dict[str, Any] | None = None) -> Vote | None:
    """Return the vote implied by an evidence row, or None if the row carries no vote.
    technician_proof NEVER votes (it shifts the prior only)."""
    value = value or {}
    if kind == EvidenceKind.CITIZEN_REPORT:
        return Vote.BROKEN
    if kind == EvidenceKind.CITIZEN_CONFIRMATION:
        return vote
    if kind == EvidenceKind.VOLUNTEER_PHOTO:
        label = value.get("label")
        return {"blocked": Vote.BROKEN, "clear": Vote.WORKS, "broken": Vote.BROKEN, "works": Vote.WORKS}.get(str(label)) if label is not None else None
    if kind == EvidenceKind.SATELLITE_CHANGE:
        return Vote.BROKEN if value.get("blockage_detected") else Vote.WORKS
    if kind == EvidenceKind.SIGNAL_SAMPLE:
        return Vote.WORKS if value.get("signal_ok") else Vote.BROKEN if "signal_ok" in value else None
    return None  # technician_proof, official_record
