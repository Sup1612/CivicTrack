"""OWNER: M3. M3 together with M1's real code: migrations, login, ledger, evidence, outbox and job discovery.

Skipped while M1's code is not on the branch. The only stand-in is M2's sample_to_vote.
Run: CT_DATABASE_URL=<empty PostGIS database> CT_TEST_M1=1 uv run pytest tests/integration/test_m3_with_m1.py
"""

import os
from pathlib import Path
from uuid import uuid4

import pytest

if not os.environ.get("CT_TEST_M1"):
    pytest.skip("needs CT_TEST_M1=1 and an empty CT_DATABASE_URL", allow_module_level=True)
pytest.importorskip("app.core.ledger_repo")
os.environ["CT_TEST_DATABASE_URL"] = os.environ["CT_DATABASE_URL"]

import fakeredis  # noqa: E402
import httpx  # noqa: E402
import test_m3_database as base  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from app.core import db as m1_db  # noqa: E402
from app.core.redis import set_redis  # noqa: E402
from app.core.security import create_token  # noqa: E402
from app.domains.decisions import router as decisions  # noqa: E402
from app.domains.reach import jobs, platform  # noqa: E402
from app.main import app  # noqa: E402
from app.workers.celery_app import celery  # noqa: E402
from civictrack_contracts.enums import Vote  # noqa: E402
from civictrack_contracts.models import DecisionCard  # noqa: E402
from sqlalchemy import text  # noqa: E402

pytestmark = [pytest.mark.m3, pytest.mark.integration]
API = Path(__file__).parents[2] / "services/api"
D, RATER, CONSENT = base.D, uuid4(), uuid4()


@pytest.fixture(scope="module")
def district():
    count = "SELECT count(*) FROM pg_tables WHERE schemaname = 'public' AND tablename NOT IN ('spatial_ref_sys', 'alembic_version')"
    assert base.query(count)[0][0] == 0, "refusing to use a database that already has tables"
    config = Config(str(API / "alembic.ini"))
    config.set_main_option("script_location", str(API / "migrations"))
    folders = (API / f"migrations/versions/m{i}" for i in (1, 2, 3))
    config.set_main_option("version_locations", " ".join(map(str, folders)))
    command.upgrade(config, "heads")
    command.downgrade(config, "m3@base")  # M1's tables must survive this, and we must be able to come back
    command.upgrade(config, "heads")
    base.query("INSERT INTO districts (id, name) VALUES (:d, 'District')", d=D)
    base.query("INSERT INTO blocks (id, district_id, name) VALUES ('block-01', :d, 'Block')", d=D)
    base.query("INSERT INTO panchayats (id, block_id, district_id, name) VALUES ('p1', 'block-01', :d, 'P')", d=D)
    base.fill_district(
        "INSERT INTO assets (id, asset_class, name, lon, lat, district_id, block_id, panchayat_id, short_code,"
        " ivr_digits) VALUES (:i, 'water_atm', 'ATM', :lon, :lat, 'district-1', 'block-01', 'p1',"
        " substr(md5(random()::text), 1, 6), '123456')"
    )
    base.query("INSERT INTO raters (id) VALUES (:r)", r=RATER)
    base.query(
        "INSERT INTO consents (id, rater_id, purpose, text_version) VALUES (:c, :r, 'signal_sample', 'v1')",
        c=CONSENT, r=RATER,
    )  # fmt: skip
    yield
    command.downgrade(config, "base")
    assert base.query(count)[0][0] == 0


@pytest.fixture(autouse=True)
def switched_on(monkeypatch):
    monkeypatch.setattr(platform.m3_settings, "live", True)
    vote = lambda s: Vote.WORKS if (s.bars_reported or 0) >= 2 else Vote.BROKEN  # noqa: E731
    monkeypatch.setattr(platform, "sample_to_vote", lambda: vote)
    set_redis(fakeredis.FakeAsyncRedis())
    m1_db.init_engine()  # every test has its own event loop, so it needs fresh connections
    decisions.get_service.cache_clear()


def login(role, sub=None, kind="staff"):
    return {"Authorization": f"Bearer {create_token(str(sub or uuid4()), role, kind=kind)}"}


def client(headers=None):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test/v1", headers=headers)


async def fetch(sql, **values):
    async with platform.transaction() as db:
        return (await db.execute(text(sql), values)).all()


async def test_jobs_are_discovered_and_run(district):
    assert {"reach.reach_pipeline_job", "reach.calibration_job", "reach.reachability_job"} <= set(celery.tasks)
    assert all(v["task"] in celery.tasks for v in celery.conf.beat_schedule.values())
    await jobs.reach_pipeline_job(D)
    rows = await fetch("SELECT reporting_reachability FROM asset_context")
    assert len(rows) == 8 and all(r[0] is not None for r in rows)
    from app.core.foreign_reads import asset_contexts

    ids = [r[0] for r in await fetch("SELECT asset_id FROM asset_context")]
    async with m1_db.sessionmaker()() as s:
        assert len(await asset_contexts(s, ids)) == 8  # M1 can read our results for stickers and priority


async def test_roles(district):
    body = dict(module="reach", problem="tower_siting", district_id=D, budget_inr=1, n_scenarios=10)
    citizen, technician = login("citizen", RATER, "citizen"), login("technician")
    assert (await client().get("/flow/graph", params={"district_id": D})).status_code == 401
    assert (await client(citizen).get("/reach/towers", params={"district_id": D})).status_code == 403
    assert (await client(technician).get("/reach/towers", params={"district_id": D})).status_code == 200
    assert (await client(technician).post("/decisions", json=body)).status_code == 403


async def test_decision_lands_in_the_real_ledger(district):
    api = client(login("district_officer"))
    body = dict(module="reach", problem="tower_siting", district_id=D, budget_inr=20_000_000, n_scenarios=20)
    ids = []
    for budget in (20_000_000, 10_000_000):
        run = await api.post("/decisions", json={**body, "budget_inr": budget})
        ids.append(run.json()["decision_id"])
    for decision_id in ids:
        card = DecisionCard.model_validate((await api.get(f"/decisions/{decision_id}")).json())
        ((seq,),) = await fetch("SELECT ledger_entry_seq FROM decision_cards WHERE decision_id = :i", i=card.decision_id)
        assert card.ledger_ref == f"ledger:{seq}"
    assert await platform.get_ledger().verify_chain()


async def test_sample_evidence_and_withdrawal(district):
    lon, lat = (float(v) for v in base.to_lonlat(706_012, 1_466_018))
    sample = dict(client_event_id="sample-real-1", geom={"lon": lon, "lat": lat}, t="2026-12-19T10:44:31Z",
                  bars_reported=0, consent_id=str(CONSENT))  # fmt: skip
    stranger, owner = client(login("citizen", uuid4(), "citizen")), client(login("citizen", RATER, "citizen"))
    assert (await stranger.post("/reach/signal-samples", json=sample)).status_code == 403
    assert await fetch("SELECT 1 FROM signal_samples") == []  # refused by M1, so we keep nothing either
    assert (await owner.post("/reach/signal-samples", json=sample)).status_code == 201
    assert (await owner.post("/reach/signal-samples", json=sample)).status_code == 200
    ((kind, cell, at),) = await fetch("SELECT kind, cell_id, lon FROM evidence")
    assert kind == "signal_sample" and cell.startswith("r") and at != lon
    assert len(await fetch("SELECT 1 FROM outbox WHERE name = 'evidence.added'")) == 1

    assert (await owner.post(f"/consents/{CONSENT}/revoke")).status_code == 200
    gone = await owner.delete("/reach/signal-samples", params={"consent_id": str(CONSENT)})
    assert gone.status_code == 204
    assert await fetch("SELECT geom, cell_id, t_bucket FROM signal_samples") == [(None, None, None)]
