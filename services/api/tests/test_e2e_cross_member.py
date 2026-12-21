"""Cross-member end-to-end (in-process): M1 ingest/ticketing + M2 verification consumers + M1 closure consumer.

Unlike test_m1_api (which emits verification.decided by hand) and tests/m2 (which use a stand-in M1 schema), this drives
the *real* M2 consumers against M1's *real* tables, with fakeredis, so it runs without docker compose.

M2 reads M1's tables with raw SQL and dashed UUID strings, which only match on PostgreSQL (SQLite stores UUIDs as hex).
So the scenario needs an empty PostgreSQL database (no PostGIS required):
    CT_E2E_PG_URL=postgresql+asyncpg://user@host:port/db uv run pytest services/api/tests/test_e2e_cross_member.py
Without it, the module is skipped."""
from __future__ import annotations

import os

import fakeredis
import pytest
from app.core.db import Base, init_engine, utcnow
from app.core.events import consume_once, ensure_group, relay_outbox
from app.domains.audit import models as _audit_models  # noqa: F401  (register M2 tables before create_all)
from app.domains.scoring import models as _scoring_models  # noqa: F401
from app.domains.verification import models as _verification_models  # noqa: F401
from sqlalchemy import text
from tests.conftest import BASE_LAT, BASE_LON, citizen, vote_body
from tests.test_m1_api import _stream_events, _to_verifying

pytestmark = pytest.mark.m1
PG = os.environ.get("CT_E2E_PG_URL")
if not PG:
    pytest.skip("set CT_E2E_PG_URL to an empty PostgreSQL database", allow_module_level=True)


@pytest.fixture
async def db():
    """Overrides the SQLite fixture from tests/conftest.py with a clean PostgreSQL schema."""
    from app.core.foreign import foreign_metadata
    from app.core.redis import set_redis
    from app.core.storage import MemoryStorage, set_storage
    from app.domains.channels.sms import SandboxGateway, set_gateway
    from app.domains.ticketing.priority import load_config

    # FKs off, as on SQLite: tests/conftest.build_world adds parent and child rows in one flush
    eng = init_engine(PG, connect_args={"server_settings": {"session_replication_role": "replica"}})
    async with eng.begin() as c:
        await c.run_sync(foreign_metadata.drop_all)
        await c.run_sync(Base.metadata.drop_all)
        await c.run_sync(Base.metadata.create_all)
        await c.run_sync(foreign_metadata.create_all)
        # M1 reads M3's asset_context.nearest_signal_spot via ST_X/ST_Y; M3's migration adds it, create_all does not.
        if (await c.execute(text("SELECT 1 FROM pg_extension WHERE extname = 'postgis'"))).first():
            await c.execute(text("ALTER TABLE asset_context ADD COLUMN IF NOT EXISTS nearest_signal_spot geometry(Point, 4326)"))
            # ... and the generated geom columns M1's migration adds (m1_202612150001_core.GEOM)
            for tbl, x, y in (("users", "home_lon", "home_lat"), ("assets", "lon", "lat"), ("technicians", "home_lon", "home_lat"),
                              ("evidence", "lon", "lat"), ("volunteer_tasks", "lon", "lat")):
                await c.execute(text(f"ALTER TABLE {tbl} ADD COLUMN IF NOT EXISTS geom geometry(Point, 4326) "
                                     f"GENERATED ALWAYS AS (ST_SetSRID(ST_MakePoint({x}, {y}), 4326)) STORED"))
        else:  # no PostGIS: shim = "no context yet"
            await c.execute(text("ALTER TABLE asset_context ADD COLUMN IF NOT EXISTS nearest_signal_spot text"))
            for fn in ("st_x", "st_y"):
                await c.execute(text(f"CREATE OR REPLACE FUNCTION {fn}(text) RETURNS float8 LANGUAGE sql AS 'SELECT NULL::float8'"))
    set_redis(fakeredis.FakeAsyncRedis())
    set_storage(MemoryStorage())
    set_gateway(SandboxGateway())
    load_config.cache_clear()
    yield
    await eng.dispose()


async def _pump(rounds: int = 10) -> None:
    """Relay the outbox and let every member's consumers drain the stream until it is quiet."""
    from app.workers.run_consumers import load_consumers

    load_consumers()
    for g in ("m1", "m2", "m3"):
        await ensure_group(g)
    for _ in range(rounds):
        await relay_outbox()
        n = 0
        for g in ("m1", "m2", "m3"):
            n += await consume_once(g, block_ms=10)
        if n == 0:
            await relay_outbox()
            if all([await consume_once(g, block_ms=10) == 0 for g in ("m1", "m2", "m3")]):
                return


async def _vote(client, tid: str, vote: str, lon_off: float) -> None:
    h = await citizen(client)
    body = vote_body(tid, vote)
    body["geom"] = {"lon": BASE_LON + lon_off, "lat": BASE_LAT}
    body["t"] = utcnow().isoformat()  # votes count only after the claim (M2 reads e.t >= claim time)
    r = await client.post("/v1/ingest/confirmation", json=body, headers=h)
    assert r.status_code in (200, 201), r.text


async def _vote_until(client, tid: str, vote: str, terminal: str, max_votes: int = 8) -> list[dict]:
    """New raters carry little weight (M2 asks for more votes until p_good crosses 1-alpha or beta): keep voting."""
    decided: list[dict] = []
    for i in range(max_votes):
        await _vote(client, tid, vote, 0.001 * i)
        await _pump()
        decided = [e["payload"] for e in await _stream_events("verification.decided") if e["payload"]["ticket_id"] == tid]
        if decided and decided[-1]["action"] == terminal:
            break
    return decided


async def test_report_claim_votes_verified_close(client, world):
    tid = await _to_verifying(client, world)
    await _pump()
    assert await _stream_events("solicitation.ranked"), "M2 did not rank solicitation after ticket.claimed_fixed"

    decided = await _vote_until(client, tid, "works", "close_verified")
    assert decided and decided[-1]["action"] == "close_verified", decided
    t = (await client.get(f"/v1/tickets/{tid}", headers=world.h("dispatcher"))).json()
    assert t["state"] == "VERIFIED_CLOSED", t["state"]  # M1's closure consumer acted on M2's decision
    led = await client.get(f"/v1/ledger/entries?kind=ticket_closure&ref_id={tid}", headers=world.h("district"))
    assert len(led.json()) == 1
    assert (await client.get("/v1/ledger/verify", headers=world.h("district"))).json()["valid"] is True

    b = await client.get(f"/v1/belief/asset/{world.assets[0]}", headers=world.h("dispatcher"))
    assert b.status_code == 200, b.text
    assert 0.0 <= b.json()["p_good"] <= 1.0
    st = await client.get(f"/v1/verification/{tid}", headers=world.h("dispatcher"))
    assert st.status_code == 200, st.text


async def test_broken_votes_reopen(client, world):
    tid = await _to_verifying(client, world)
    before = (await client.get(f"/v1/tickets/{tid}", headers=world.h("dispatcher"))).json()
    await _pump()
    decided = await _vote_until(client, tid, "broken", "reopen_escalate")
    assert decided and decided[-1]["action"] == "reopen_escalate", decided
    after = (await client.get(f"/v1/tickets/{tid}", headers=world.h("dispatcher"))).json()
    assert after["escalation_level"] == before["escalation_level"] + 1
    assert after["sla_deadline"] == before["sla_deadline"]


async def test_cross_member_read_routes(client, world):
    r = await client.get("/v1/audits/certificate?scope=block:blk-gubbi", headers=world.h("district"))
    assert r.status_code == 200 and r.headers.get("X-CT-Stub") != "1", r.text
    assert r.json()["upper_bound"] == 1.0  # no audits yet
    r = await client.get(f"/v1/scores/technicians/{world.technicians[0]}", headers=world.h("district"))
    assert r.status_code in (200, 404), r.text  # 404 = "no score yet"; must not be 401/500
