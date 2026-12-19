"""Every fixture must parse with the canonical models, and the event contract must be self-consistent.
Run: uv run pytest tests/contract -q   (owned jointly; change only via Contract PR)"""

import json
from pathlib import Path

import pytest
from civictrack_contracts import EVENT_CONTRACT, EventName
from civictrack_contracts import models as m
from pydantic import ValidationError

FIX = Path(__file__).resolve().parents[2] / "contracts" / "fixtures"
MAP = {
    "evidence_in.confirmation.json": m.EvidenceIn,
    "ticket.claimed_fixed.json": m.TicketOut,
    "belief_state.asset.json": m.BeliefState,
    "audit_certificate.block.json": m.AuditCertificate,
    "decision_card.towers.json": m.DecisionCard,
    "signal_sample_in.pwa.json": m.SignalSampleIn,
}


@pytest.mark.contract
@pytest.mark.parametrize("name,model", MAP.items())
def test_fixture_parses(name, model):
    model.model_validate(json.loads((FIX / name).read_text()))


@pytest.mark.contract
def test_reachability_fixture():
    for row in json.loads((FIX / "reachability_list.json").read_text()):
        m.ReachabilityItem.model_validate(row)


@pytest.mark.contract
def test_every_event_has_contract():
    assert set(EVENT_CONTRACT) == set(EventName)
    for name, (producer, consumers, keys) in EVENT_CONTRACT.items():
        assert producer not in consumers, f"{name}: producer must not consume own event"
        assert keys, f"{name}: required payload keys missing"


@pytest.mark.contract
def test_evidence_requires_exactly_one_target():
    base = json.loads((FIX / "evidence_in.confirmation.json").read_text())
    base["asset_id"] = "a5e7f1c0-1111-4222-8333-444455556666"
    with pytest.raises(ValidationError):
        m.EvidenceIn.model_validate(base)

