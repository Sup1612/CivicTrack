"""M3 routes without a database: the async decision flow, events, errors and privacy rules (M3-V07, V08, V20)."""

import asyncio
import json
from pathlib import Path
from uuid import UUID, uuid4

import httpx
import numpy as np
import pytest
from app.core.ledger import payload_to_bytes
from app.domains.decisions import router as decisions
from app.domains.decisions.repository import StoredRun
from app.domains.decisions.service import DecisionService, Source
from app.domains.reach import platform, service
from app.main import app
from civictrack_contracts.enums import CandidateKind, ProblemKind
from civictrack_contracts.fakes import FakeLedger
from civictrack_contracts.models import Candidate, DataVersionRef, DecisionCard, SignalSampleIn
from ct_engine.decision_card import DecisionInputs, ledger_payload
from ct_engine.preventive_plugin import PreventiveObjective

pytestmark = pytest.mark.m3
PROBLEM = ProblemKind.PREVENTIVE_VISITS
BODY = dict(module="care", problem=PROBLEM.value, district_id="d1", budget_inr=3000, n_scenarios=20)


class MemoryStore:
    def __init__(self):
        self.runs = {}

    async def start(self, decision_id, request):
        self.runs[decision_id] = StoredRun("running", request)

    async def finish(self, card, ledger_seq, scenario_key, seconds):
        self.runs[card.decision_id] = StoredRun("ready", card.request, card)

    async def fail(self, decision_id, error):
        self.runs[decision_id] = StoredRun("failed", self.runs[decision_id].request, error=error)

    async def get(self, decision_id):
        return self.runs.get(decision_id)

    async def open_tasks(self, district_id, limit):
        return [t for r in self.runs.values() if r.card for t in r.card.pending_verification][:limit]


def prepared(request):
    candidates = [
        Candidate(candidate_id=f"visit-{i}", kind=CandidateKind.PREVENTIVE_VISIT, cost_inr=1000, group_id="block-01",
                  label=f"Visit {i}", payload={"risk_30d": 0.1 * (i + 1), "expected_downtime_days_if_fail": 4})
        for i in range(6)
    ]  # fmt: skip
    people = {c.candidate_id: 100.0 for c in candidates}
    objective = PreventiveObjective(candidates, people, request.n_scenarios, request.seed, request.risk_rho)
    versions = [DataVersionRef(dataset="made-up", version="1", sha256="0" * 64)]
    return candidates, DecisionInputs(objective, objective.as_exact_problem(), versions)


class World:
    def __init__(self, monkeypatch):
        self.store, self.ledger, self.events, self.builds = MemoryStore(), FakeLedger(), [], 0
        self.error = None
        self.version = "v1"
        sources = {PROBLEM: Source(self._fingerprint, self._load)}
        self.service = DecisionService(self.store, lambda: self.ledger, self._publish, sources)
        monkeypatch.setattr(platform.m3_settings, "live", True)
        for guard in (platform.staff, platform.officer, platform.staff_or_stub):
            monkeypatch.setitem(app.dependency_overrides, guard, lambda: None)
        monkeypatch.setitem(app.dependency_overrides, decisions.get_service, lambda: self.service)
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test/v1")

    async def _fingerprint(self, district_id):
        return self.version

    async def _load(self, request):
        def build():
            self.builds += 1
            if self.error:
                raise self.error
            return prepared(request)

        return build

    async def _publish(self, name, payload):
        self.events.append((name.value, payload))


@pytest.fixture
def world(monkeypatch):
    return World(monkeypatch)


async def test_decision_run_and_ledger_link(world):
    started = await world.client.post("/decisions", json=BODY)
    assert started.status_code == 202 and started.json()["status"] == "running"
    decision_id = started.json()["decision_id"]
    reply = await world.client.get(f"/decisions/{decision_id}")  # httpx waits for background tasks
    assert reply.status_code == 200 and "X-CT-Stub" not in reply.headers
    card = DecisionCard.model_validate(reply.json())
    assert str(card.decision_id) == decision_id and card.disclaimer
    assert {b.name for b in card.baselines} >= {"random", "largest_first", "exact_ilp"}

    (entry,) = world.ledger.entries
    assert card.ledger_ref == f"ledger:{entry.seq}" and entry.ref_id == decision_id
    import hashlib

    assert hashlib.sha256(payload_to_bytes(ledger_payload(card))).hexdigest() == entry.payload_hash
    assert world.events[0] == (
        "decision.created", {"decision_id": decision_id, "module": "care", "ledger_ref": card.ledger_ref}
    )  # fmt: skip


async def test_budget_slider_reuses_scenarios(world):
    first = (await world.client.post("/decisions", json=BODY)).json()["decision_id"]
    rerun = await world.client.post(f"/decisions/{first}/rerun", params={"budget_inr": 1000})
    second = rerun.json()["decision_id"]
    card = (await world.client.get(f"/decisions/{second}")).json()
    assert rerun.status_code == 202 and second != first
    assert card["request"]["budget_inr"] == 1000 and card["cost_inr"] <= 1000
    assert world.builds == 1
    world.version = "v2"  # new data in the database
    await world.client.post(f"/decisions/{first}/rerun", params={"budget_inr": 1000})
    assert world.builds == 2
    assert (await world.client.post(f"/decisions/{uuid4()}/rerun?budget_inr=1")).status_code == 404


async def test_waiting_failed_and_unknown_runs(world):
    request = decisions.DecisionRequest(**BODY)
    waiting = uuid4()
    await world.store.start(waiting, request)
    reply = await world.client.get(f"/decisions/{waiting}")
    assert reply.status_code == 202 and reply.json() == {"decision_id": str(waiting), "status": "running"}
    for unknown in (uuid4(), "x"):
        assert (await world.client.get(f"/decisions/{unknown}")).status_code == 404

    for error, text in ((ValueError("no candidates"), "no candidates"), (KeyError("secret detail"), "internal error")):
        world.error, world.version = error, text
        failed = (await world.client.post("/decisions", json=BODY)).json()["decision_id"]
        reply = await world.client.get(f"/decisions/{failed}")
        assert reply.status_code == 422 and reply.json()["detail"] == text
    tower = {**BODY, "module": "reach", "problem": "tower_siting"}
    assert (await world.client.post("/decisions", json=tower)).status_code == 501
    assert (await world.client.post("/decisions", json={**BODY, "budget_inr": -1})).status_code == 422


async def test_event_bus_failure_keeps_the_card(world):
    async def broken(name, payload):
        raise ConnectionError

    world.service.publish = broken
    decision_id = (await world.client.post("/decisions", json=BODY)).json()["decision_id"]
    assert (await world.client.get(f"/decisions/{decision_id}")).status_code == 200


async def test_missing_teammate_parts_are_reported(monkeypatch):
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test/v1")
    for path in ("/reach/gap-map?district_id=d", "/flow/graph?district_id=d", "/decisions/voi/tasks?district_id=d"):
        assert (await client.get(path)).status_code == 503
    with pytest.raises(platform.NotReady, match="M9"):
        platform._teammate("app.domains.channels.nothing", "x", "M9")


async def test_no_access_without_login(monkeypatch):
    """Switched on: 401 from M1's login, or 503 while that does not exist. Never data."""
    monkeypatch.setattr(platform.m3_settings, "live", True)
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test/v1")
    paths = [p for p in app.openapi()["paths"] if p.startswith(("/v1/reach", "/v1/flow", "/v1/decisions"))]
    assert len(paths) == 10
    for path in paths:
        for method in app.openapi()["paths"][path]:
            url = path.removeprefix("/v1").replace("{layer}", "towers").replace("{decision_id}", str(uuid4()))
            url = url.replace("{edge_id}", str(uuid4())) + "?district_id=d&budget_inr=1&consent_id=" + str(uuid4())
            reply = await client.request(method, url)
            assert reply.status_code in (401, 503), (method, url, reply.status_code)


def test_samples_are_coarsened():
    path = Path(__file__).parents[3] / "contracts/fixtures/signal_sample_in.pwa.json"
    raw = SignalSampleIn.model_validate(json.loads(path.read_text()))
    raw = raw.model_copy(update={"t": raw.t.replace(minute=44, second=31)})
    sample, cell_id = service.coarsen(raw)
    assert (sample.t.minute, sample.t.second) == (30, 0)
    before, after = (np.array(service.to_metric(s.geom.lon, s.geom.lat)) for s in (raw, sample))
    assert 0 < np.hypot(*(before - after)) <= 50
    assert service.cell_id_at(*before) == cell_id
    again, same_cell = service.coarsen(sample)
    assert again.geom.lon == pytest.approx(sample.geom.lon) and same_cell == cell_id
    evidence = service.as_evidence(sample, cell_id)
    assert evidence.cell_id == cell_id and evidence.rater_id is None and evidence.geom == sample.geom
    assert evidence.value["consent_id"] == str(raw.consent_id)  # M1 needs it to erase the place later


def test_runs_do_not_overlap(world):
    """Two districts at once would need twice the memory."""
    active = peak = 0
    real = world.service._prepared

    async def watched(request):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.01)
        active -= 1
        return await real(request)

    async def both():
        world.service._prepared = watched
        ids = [await world.service.start(decisions.DecisionRequest(**BODY)) for _ in range(2)]
        await asyncio.gather(*(world.service.run(i, world.store.runs[i].request) for i in ids))
        return ids

    ids = asyncio.run(both())
    assert peak == 1 and all(world.store.runs[UUID(str(i))].status == "ready" for i in ids)
