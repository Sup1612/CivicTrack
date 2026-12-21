"""HTTP contract, authorization and migration/model parity for M2 (M2-V20, V23, V31)."""
from __future__ import annotations

import importlib.util
import uuid
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from app.core import db as core_db
from app.core.security import create_token
from app.domains.scoring import service as sc
from app.domains.scoring.models import TechnicianScoreRow
from app.domains.verification import deps
from app.domains.verification import service as vs
from app.main import app
from civictrack_contracts.fakes import FakeLedger
from civictrack_contracts.models import AuditCertificate, BeliefState, Candidate
from ct_synth.world import build_world
from httpx import ASGITransport, AsyncClient

from .conftest import dt
from .loader import iso, load_static, load_tickets

pytestmark = pytest.mark.m2
SMALL = dict(n_assets=40, n_raters=300, n_habitations=100, n_panchayats=8, days=150)
H = lambda role, sub="u1": {"Authorization": f"Bearer {create_token(sub, role)}"}    # noqa: E731  (M1 JWT)


@pytest.fixture
async def client(maker, bus):
    ledger = FakeLedger()
    async def sess():
        async with maker() as s:
            yield s
    app.dependency_overrides[core_db.get_session] = sess
    app.dependency_overrides[deps.get_publisher] = lambda: bus
    app.dependency_overrides[deps.get_ledger] = lambda: ledger
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
async def seeded(maker, bus):
    w = build_world(2, SMALL)
    async with maker() as s:
        await load_static(s, w); await load_tickets(s, w); await s.commit()
        ctx = vs.Ctx(s, bus, iso("2026-11-20T00:00:00Z"))
        await vs.refit_hazards(ctx); await sc.refit_scores(ctx); await s.commit()
    return w


async def test_authentication_and_roles(client, seeded):
    assert (await client.get("/v1/belief/asset/x")).status_code == 401                              # no principal
    assert (await client.get("/v1/audits", headers=H("citizen"))).status_code == 403                # wrong role
    assert (await client.post("/v1/audits/abc/result", json={"still_broken": True}, headers=H("panchayat_officer"))).status_code == 403
    assert (await client.get("/v1/risk/assets", headers=H("technician"))).status_code == 403
    assert (await client.get("/v1/audits/certificate?scope=block:x", headers=H("citizen"))).status_code == 200


async def test_belief_and_certificate_contract(client, seeded, maker, bus):
    aid = seeded["static"]["assets"][0]["id"]
    assert (await client.get(f"/v1/belief/asset/{aid}", headers=H("admin"))).status_code == 404
    async with maker() as s:
        await vs.refresh_asset_belief(vs.Ctx(s, bus, dt(1)), aid); await s.commit()
    r = await client.get(f"/v1/belief/asset/{aid}", headers=H("admin"))
    assert r.status_code == 200 and "x-ct-stub" not in {k.lower() for k in r.headers}
    BeliefState.model_validate(r.json())
    b = await client.post("/v1/belief/batch", json={"items": [{"object_kind": "asset", "object_id": aid}, {"object_kind": "asset", "object_id": "missing"}]}, headers=H("admin"))
    assert b.status_code == 200 and len(b.json()["items"]) == 1
    assert (await client.get("/v1/belief/bogus/x", headers=H("admin"))).status_code == 422
    c = await client.get("/v1/audits/certificate?scope=district:demo", headers=H("citizen"))
    AuditCertificate.model_validate(c.json()); assert c.json()["upper_bound"] == 1.0 and c.json()["n_audits"] == 0
    assert (await client.get("/v1/audits/certificate?scope=nonsense", headers=H("admin"))).status_code == 422


async def test_audit_result_endpoint_updates_certificate(client, seeded, maker, bus):
    from app.domains.audit import service as au
    ledger = FakeLedger()
    async with maker() as s:
        await au.run_audit_sampling(vs.Ctx(s, bus, iso("2027-01-01T00:00:00Z")), ledger, fraction=0.5, seed=5); await s.commit()
    pend = (await client.get("/v1/audits?pending_only=true&limit=5", headers=H("auditor"))).json()
    assert len(pend) == 5 and all(a["audit_kind"] == "random" for a in pend)
    aid = str(uuid.uuid4())
    assert (await client.post(f"/v1/audits/{aid}/result", json={"still_broken": True}, headers=H("auditor"))).status_code == 404
    r = await client.post(f"/v1/audits/{pend[0]['audit_id']}/result", json={"still_broken": True}, headers=H("auditor", str(uuid.uuid4())))
    assert r.status_code == 200 and r.json()["still_broken"] is True
    cert = (await client.get("/v1/audits/certificate?scope=district:demo", headers=H("admin"))).json()
    assert cert["n_audits"] == 1 and cert["n_false_closures"] == 1 and 0 < cert["upper_bound"] <= 1.0 and cert["ledger_ref"]


async def test_score_privacy(client, seeded, maker):                                                  # M2-V23
    async with maker() as s:
        rows = (await s.execute(sa.select(TechnicianScoreRow))).scalars().all()
        tech = rows[0]; other = rows[1].technician_id; block = tech.block_id; tid = tech.technician_id
    assert (await client.get(f"/v1/scores/technicians/{tid}", headers=H("technician", tid))).status_code == 200      # self
    assert (await client.get(f"/v1/scores/technicians/{other}", headers=H("technician", tid))).status_code == 403    # someone else
    assert (await client.get(f"/v1/scores/technicians/{tid}", headers=H("panchayat_officer"))).status_code == 403    # no consent
    assert (await client.get("/v1/scores/technicians/ranking", headers=H("panchayat_officer"))).status_code == 403
    assert (await client.get("/v1/scores/technicians/ranking", headers=H("admin"))).json() == []                       # nobody consented
    agg = await client.get(f"/v1/scores/blocks/{block}", headers=H("panchayat_officer"))
    assert agg.status_code == 200 and agg.json()["n_technicians"] >= 1
    async with maker() as s:
        (await s.get(TechnicianScoreRow, tid)).consent_publish = True; await s.commit()
    assert (await client.get(f"/v1/scores/technicians/{tid}", headers=H("panchayat_officer"))).status_code == 200
    assert [x["technician_id"] for x in (await client.get("/v1/scores/technicians/ranking", headers=H("admin"))).json()] == [tid]


async def test_delay_mix_and_risk_routes(client, seeded):
    pid = seeded["static"]["panchayats"][0]["id"]
    r = await client.get(f"/v1/scores/panchayats/{pid}/delay-cause-mix", headers=H("panchayat_officer"))
    assert r.status_code == 200 and set(r.json()["mix"]) == {"parts", "budget", "access", "power", "technician"}
    ra = await client.get("/v1/risk/assets?limit=10", headers=H("district_officer")).json() if False else (await client.get("/v1/risk/assets?limit=10", headers=H("district_officer"))).json()
    assert len(ra) == 10 and ra == sorted(ra, key=lambda x: (-x["risk_30d"], x["asset_id"]))
    pc = (await client.get("/v1/risk/preventive-candidates?district_id=demo&limit=15", headers=H("district_officer"))).json()
    assert len(pc) == 15
    for c in pc:
        Candidate.model_validate(c); assert c["kind"] == "preventive_visit" and set(c["payload"]) >= {"asset_id", "risk_30d", "expected_downtime_days_if_fail", "pop_served"}


async def test_verification_status_route(client, maker, bus):
    from .loader import insert_evidence
    from .test_verification_service import _simple_ticket, vote
    await _simple_ticket(maker)
    tid = "11111111-0000-4000-8000-000000000001"
    assert (await client.get("/v1/verification/99999999-0000-4000-8000-000000000000", headers=H("dispatcher"))).status_code == 404   # no activity at all
    first = (await client.get(f"/v1/verification/{tid}", headers=H("dispatcher"))).json()
    assert first["latest_action"] is None and len(first["history"]) == 1 and first["history"][0]["p_good"] == pytest.approx(0.7)      # prior only
    async with maker() as s:
        ctx = vs.Ctx(s, bus, dt(12))
        await insert_evidence(s, vote(1, "works", "a", 11)); await vs.process_evidence(ctx, vote(1, "works", "a", 11)["id"]); await s.commit()
    r = (await client.get(f"/v1/verification/{tid}", headers=H("dispatcher"))).json()
    assert r["latest_action"] == "request_more" and len(r["history"]) == 2 and r["history"][1]["n_votes"] == 1


def test_migration_matches_models():                                                                   # M2-V31
    path = Path(__file__).resolve().parents[2] / "migrations/versions/m2/m2_202612201000_belief_tables.py"
    spec = importlib.util.spec_from_file_location("m2mig", path); mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    assert mod.branch_labels == ("m2",) and mod.depends_on == "m1_202612150001_core" and mod.down_revision is None
    eng = sa.create_engine("sqlite://")
    with eng.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            mod.upgrade()
        insp = sa.inspect(conn)
        m2_tables = {"belief_states", "rater_reliability", "solicitations", "verification_decisions", "asset_hazards", "audits", "audit_certificates", "audit_sample_runs", "technician_scores"}
        assert m2_tables <= set(insp.get_table_names())
        for t in m2_tables:
            mig_cols = {c["name"]: c for c in insp.get_columns(t)}
            model_cols = {c.name: c for c in core_db.Base.metadata.tables[t].columns}
            assert set(mig_cols) == set(model_cols), t
            for name, mc in model_cols.items():
                assert mig_cols[name]["nullable"] == mc.nullable or mc.primary_key, (t, name)
        with Operations.context(MigrationContext.configure(conn)):
            mod.downgrade()
        assert not (m2_tables & set(sa.inspect(conn).get_table_names()))
