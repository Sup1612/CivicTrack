"""Bundle validity tests (M2-V26, M2-V27)."""
import hashlib
import json
import re
from pathlib import Path

import pytest
from civictrack_contracts.models import EvidenceOut
from ct_synth.world import generate

ROOT = Path(__file__).resolve().parents[3]
ALLOWED = {"REPORTED": {"TRIAGED"}, "TRIAGED": {"ASSIGNED"}, "ASSIGNED": {"IN_REPAIR"}, "IN_REPAIR": {"CLAIMED_FIXED"},
           "CLAIMED_FIXED": {"VERIFYING"}, "VERIFYING": {"VERIFIED_CLOSED", "REOPENED", "UNVERIFIED_CLOSED"},
           "REOPENED": {"ASSIGNED"}, "VERIFIED_CLOSED": set(), "UNVERIFIED_CLOSED": set()}


@pytest.fixture(scope="module")
def bundle(tmp_path_factory):
    out = tmp_path_factory.mktemp("w"); generate(42, {}, out); return out


@pytest.mark.m2
def test_manifest_hashes_and_layout(bundle):
    m = json.loads((bundle / "manifest.json").read_text())
    expected = {"geography.json", "habitations.geojson", "assets.geojson", "technicians.json", "raters.json", "tickets.jsonl",
                "evidence.jsonl", "towers.geojson", "flow_nodes.geojson", "flow_edges.geojson", "truth.json"}
    assert expected <= set(m["files"])
    for name, digest in m["files"].items():
        assert hashlib.sha256((bundle / name).read_bytes()).hexdigest() == digest
    assert m["counts"]["assets"] == 150 and m["counts"]["raters"] == 3000


@pytest.mark.m2
def test_evidence_rows_parse_as_contract_model(bundle):
    n = 0
    for line in (bundle / "evidence.jsonl").read_text().splitlines():
        EvidenceOut.model_validate(json.loads(line)); n += 1
    assert n > 1000


@pytest.mark.m2
def test_ticket_histories_follow_the_state_machine(bundle):
    states = set()
    for line in (bundle / "tickets.jsonl").read_text().splitlines():
        t = json.loads(line); h = t["history"]
        assert h[0]["state"] == "REPORTED" and h[-1]["state"] == t["final_state"]
        for a, b in zip(h, h[1:]):
            assert b["state"] in ALLOWED[a["state"]], (a, b)
            assert a["at"] <= b["at"]
        states |= {x["state"] for x in h}
        assert "REASSIGNED" not in states
    assert {"VERIFIED_CLOSED", "UNVERIFIED_CLOSED", "REOPENED"} <= states


@pytest.mark.m2
def test_flow_cascades_have_series_structure(bundle):
    nodes = json.loads((bundle / "flow_nodes.geojson").read_text())["features"]
    edges = json.loads((bundle / "flow_edges.geojson").read_text())["features"]
    assert sum(n["properties"]["kind"] == "tank" for n in nodes) == 24 and sum(n["properties"]["kind"] == "culvert" for n in nodes) == 21
    assert len(edges) == 42 and 0 < sum(e["properties"]["truth_blocked"] for e in edges) < len(edges)


@pytest.mark.m2
def test_scenarios_differ_and_are_deterministic(tmp_path):
    a = tmp_path / "a"; b = tmp_path / "b"; c = tmp_path / "c"
    generate(7, {}, a, scenario="collusion"); generate(7, {}, b, scenario="collusion"); generate(7, {}, c, scenario="baseline")
    assert (a / "evidence.jsonl").read_bytes() == (b / "evidence.jsonl").read_bytes()
    assert (a / "evidence.jsonl").read_bytes() != (c / "evidence.jsonl").read_bytes()


@pytest.mark.m2
def test_no_truth_leak():  # M2-V27: only evaluation code may read truth_* fields
    pat = re.compile(r"truth_")
    offenders = []
    scan = [ROOT / "services/api/app", ROOT / "libs/ct_belief/src", ROOT / "libs/ct_engine/src", ROOT / "libs/ct_reach/src",
            ROOT / "libs/ct_flow/src", ROOT / "contracts/python"]
    for base in scan:
        for f in base.rglob("*.py"):
            if pat.search(f.read_text(encoding="utf-8")):
                offenders.append(str(f.relative_to(ROOT)))
    assert not offenders, f"truth_* referenced outside evaluation code: {offenders}"
