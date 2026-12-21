"""OWNER: M3. The M3 API on a real PostGIS database (M3-V12, V17, V19, V20, V21 and the tower part of V07).

M1's and M2's parts do not exist yet, so this test brings small stand-ins for them: their tables, the ledger, the
event bus, record_evidence and sample_to_vote. It therefore does not replace IT-07 to IT-10.

Run: CT_TEST_DATABASE_URL=postgresql+asyncpg://ct:ct@localhost:55432/civictrack uv run pytest tests/integration -m m3
The database must be empty; the test refuses to touch one that has tables.
"""

import asyncio
import os
import shutil
import sys
from pathlib import Path
from uuid import UUID, uuid4

import httpx
import numpy as np
import pytest
from alembic import command
from alembic.config import Config
from app.domains.decisions import router as decisions
from app.domains.reach import platform, service
from app.domains.reach import repository as repo
from app.main import app
from civictrack_contracts.enums import Vote
from civictrack_contracts.fakes import FakeLedger
from civictrack_contracts.models import DecisionCard, ReachabilityItem
from ct_reach.grid import to_lonlat
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

ROOT = Path(__file__).parents[2]
sys.path.insert(0, str(ROOT / "libs/ct_reach/tests"))
from reach_world import make_world  # noqa: E402

URL = os.environ.get("CT_TEST_DATABASE_URL")
pytestmark = [
    pytest.mark.m3,
    pytest.mark.integration,
    pytest.mark.skipif(not URL, reason="needs CT_TEST_DATABASE_URL"),
]
D, CONSENT, REVOKED = "district-1", uuid4(), uuid4()
EDGES = {name: uuid4() for name in ("up", "down", "decoy")}

ENV_PY = """
import asyncio, os
from alembic import context
from sqlalchemy.ext.asyncio import create_async_engine
def go(connection):
    context.configure(connection=connection)
    with context.begin_transaction():
        context.run_migrations()
async def main():
    async with create_async_engine(os.environ["CT_TEST_DATABASE_URL"]).begin() as connection:
        await connection.run_sync(go)
asyncio.run(main())
"""
# Copied from M1's branch: its versions of our tables, which our migration must cope with.
M1_CORE = '''
from alembic import op
revision, down_revision, branch_labels, depends_on = "m1_202612150001_core", None, ("m1",), None
def upgrade():
    for sql in (
        "CREATE TABLE assets (id uuid PRIMARY KEY, geom geometry(Point, 4326), block_id text)",
        "CREATE TABLE consents (id uuid PRIMARY KEY, purpose text, revoked_at timestamptz)",
        "CREATE TABLE belief_states (object_kind text, object_id text, p_good float8, ci_low float8, ci_high float8,"
        " n_effective_votes float8, updated_at timestamptz, ledger_ref text, PRIMARY KEY (object_kind, object_id))",
        "CREATE TABLE habitations (id varchar(80) PRIMARY KEY, pop integer, deprivation_idx double precision,"
        " panchayat_id varchar(64), block_id varchar(64), geom geometry(Geometry,4326))",
        "CREATE TABLE asset_context (asset_id uuid PRIMARY KEY REFERENCES assets(id), pop_served double precision,"
        " deprivation_idx double precision, reporting_reachability double precision, best_fallback_channel varchar(24),"
        " nearest_signal_spot geometry(Point,4326), nearest_signal_spot_distance_m double precision,"
        " updated_at timestamptz NOT NULL DEFAULT now())",
        "CREATE TABLE demand_cells (cell_id varchar(40) PRIMARY KEY, w double precision, geom geometry(Geometry,4326))",
        "CREATE TABLE towers (id varchar(80) PRIMARY KEY, operator varchar(40), tech varchar(10), source varchar(40),"
        " conf double precision, geom geometry(Point,4326))",
        "CREATE TABLE candidate_sites (id varchar(80) PRIMARY KEY, cost_inr integer, block_id varchar(64),"
        " geom geometry(Point,4326))",
        "CREATE TABLE coverage_cells (cell_id varchar(40) NOT NULL, operator varchar(40) NOT NULL, tech varchar(10),"
        " p_model double precision, geom geometry(Geometry,4326), PRIMARY KEY (cell_id, operator))",
        "CREATE TABLE signal_samples (id uuid PRIMARY KEY, client_event_id varchar(120) UNIQUE, consent_id uuid"
        " REFERENCES consents(id), cell_id varchar(40), t timestamptz, operator varchar(40), tech varchar(10),"
        " rsrp_dbm double precision, bars_reported integer, rtt_ms double precision, effective_type varchar(10),"
        " device_class varchar(20), asset_id uuid, geom geometry(Point,4326))",
        "CREATE TABLE flow_nodes (id varchar(80) PRIMARY KEY, kind varchar(16), storage_m3 double precision,"
        " geom geometry(Point,4326))",
        "CREATE TABLE flow_edges (id uuid PRIMARY KEY, src varchar(80) REFERENCES flow_nodes(id),"
        " dst varchar(80) REFERENCES flow_nodes(id), capacity_q double precision, recon_conf double precision,"
        " geom geometry(LineString,4326))",
        "CREATE TABLE decision_cards (decision_id uuid PRIMARY KEY, module varchar(10), problem varchar(30), request jsonb,"
        " card jsonb, ledger_entry_seq integer, created_at timestamptz NOT NULL DEFAULT now())",
        "CREATE TABLE scenario_runs (id uuid PRIMARY KEY, decision_id uuid REFERENCES decision_cards(decision_id),"
        " n_scenarios integer, seed integer, created_at timestamptz NOT NULL DEFAULT now())",
    ):
        op.execute(sql)
def downgrade():
    for table in ("scenario_runs", "decision_cards", "flow_edges", "flow_nodes", "signal_samples", "coverage_cells",
                  "candidate_sites", "towers", "demand_cells", "asset_context", "habitations", "belief_states",
                  "consents", "assets"):
        op.execute(f"DROP TABLE {table}")
'''


def query(sql, **values):
    async def run():
        async with create_async_engine(URL, poolclass=NullPool).begin() as db:
            result = await db.execute(text(sql), values)
            return result.all() if result.returns_rows else None

    return asyncio.run(run())


@pytest.fixture(scope="module")
def migrated(tmp_path_factory):
    ours = "SELECT count(*) FROM pg_tables WHERE schemaname = 'public' AND tablename NOT IN ('spatial_ref_sys', 'alembic_version')"
    assert query(ours)[0][0] == 0, "refusing to use a database that already has tables"
    folder = tmp_path_factory.mktemp("migrations")
    (folder / "versions").mkdir()
    (folder / "env.py").write_text(ENV_PY)
    (folder / "versions/m1_core.py").write_text(M1_CORE)
    # M3's migration depends on M2's (tiles_flow_edges reads belief_states); M1_CORE above stands in for that table.
    (folder / "versions/m2_stand_in.py").write_text(
        'revision, down_revision, branch_labels, depends_on = "m2_202612201000", None, ("m2",), None\n'
        "def upgrade(): pass\ndef downgrade(): pass\n"
    )
    for path in (ROOT / "services/api/migrations/versions/m3").glob("*.py"):
        shutil.copy(path, folder / "versions")
    config = Config()
    config.set_main_option("script_location", str(folder))
    command.upgrade(config, "heads")
    yield config
    command.downgrade(config, "base")
    assert query(ours)[0][0] == 0


def fill_district(assets_sql="INSERT INTO assets VALUES (:i, ST_SetSRID(ST_MakePoint(:lon, :lat), 4326), 'block-01')"):
    """Write the made-up test district into the tables."""
    world = make_world(n_candidates=12)
    grid, demand = world.terrain.grid, world.demand
    x, y = grid.centres()

    def places(px, py):
        lon, lat = to_lonlat(px, py)
        return {"lon": np.atleast_1d(lon).tolist(), "lat": np.atleast_1d(lat).tolist()}

    point = "ST_SetSRID(ST_MakePoint(lon, lat), 4326)"
    query(
        f"INSERT INTO demand_cells (cell_id, district_id, geom, population, deprivation_idx, criticality, elevation_m,"
        f" land_cover) SELECT c, '{D}', {point}, p, d, k, z, l FROM unnest(CAST(:c AS text[]), CAST(:lon AS float8[]),"
        f" CAST(:lat AS float8[]), CAST(:p AS float8[]), CAST(:d AS float8[]), CAST(:k AS float8[]),"
        f" CAST(:z AS float8[]), CAST(:l AS int[])) t(c, lon, lat, p, d, k, z, l)",
        c=[grid.cell_id(i) for i in range(grid.n_cells)], **places(x, y), p=demand.population.tolist(),
        d=demand.deprivation.tolist(), k=demand.criticality.tolist(), z=world.terrain.elevation_m.ravel().tolist(),
        l=world.terrain.land_cover.ravel().tolist(),
    )  # fmt: skip
    v = demand.village_cells
    query(
        f"INSERT INTO habitations (id, district_id, block_id, name, cell_id, geom, population) SELECT c, '{D}',"
        f" 'block-01', 'Village', c, {point}, 10 FROM unnest(CAST(:c AS text[]), CAST(:lon AS float8[]),"
        f" CAST(:lat AS float8[])) t(c, lon, lat)",
        c=[grid.cell_id(i) for i in v], **places(x[v], y[v]),
    )  # fmt: skip
    for i, site in enumerate(world.existing):
        query(
            "INSERT INTO towers (id, district_id, operator, techs, sources, geom, conf) VALUES (:i, :d, :o,"
            " CAST(:t AS text[]), '{opencellid}', ST_SetSRID(ST_MakePoint(:lon, :lat), 4326), 0.9)",
            i=site.site_id, d=D, o=["jio", "airtel"][i % 2], t=["4g"] if i else ["2g"],
            **{k: w[0] for k, w in places(site.x_m, site.y_m).items()},
        )  # fmt: skip
    for c in world.candidates:
        query(
            "INSERT INTO candidate_sites (id, district_id, block_id, label, origin, site_type, geom, cost_inr) VALUES"
            " (:i, :d, :b, CAST(:i AS varchar), 'hilltop', 'new_small', ST_SetSRID(ST_MakePoint(:lon, :lat), 4326), :c)",
            i=c.site.site_id, d=D, b=c.block_id, c=c.cost_inr,
            **{k: w[0] for k, w in places(c.site.x_m, c.site.y_m).items()},
        )  # fmt: skip
    for cell in v[:8]:
        query(assets_sql, i=uuid4(),
              **{k: w[0] for k, w in places(x[cell], y[cell]).items()})  # fmt: skip
    return world


@pytest.fixture(scope="module")
def district(migrated):
    world = fill_district()
    for consent, revoked in ((CONSENT, "NULL"), (REVOKED, "now()")):
        query(f"INSERT INTO consents VALUES (:i, 'signal_sample', {revoked})", i=consent)
    return world


@pytest.fixture
def stand_ins(monkeypatch):
    """Replaces what M1 and M2 have not delivered yet."""
    events, evidence = [], []

    async def publish(name, payload):
        events.append((name.value, payload))

    class Sampler:
        def draw(self, beliefs, n, seed):
            return np.random.default_rng(seed).random((n, len(beliefs))) < [b.p_good for b in beliefs]

    monkeypatch.setattr(platform.m3_settings, "live", True)
    monkeypatch.setattr(platform, "engine", lambda: create_async_engine(URL, poolclass=NullPool))
    monkeypatch.setattr(platform, "publisher", lambda: publish)
    ledger = FakeLedger()
    monkeypatch.setattr(platform, "get_ledger", lambda: ledger)
    for guard in (platform.signed_in, platform.staff, platform.officer, platform.staff_or_stub):
        monkeypatch.setitem(app.dependency_overrides, guard, lambda: None)
    monkeypatch.setattr(platform, "belief_sampler", Sampler)
    monkeypatch.setattr(platform, "record_evidence", lambda e, db, user: asyncio.sleep(0, evidence.append(e)))
    vote = lambda s: Vote.WORKS if (s.bars_reported or 0) >= 2 else Vote.BROKEN  # noqa: E731
    monkeypatch.setattr(platform, "sample_to_vote", lambda: vote)
    decisions.get_service.cache_clear()
    yield events, evidence
    decisions.get_service.cache_clear()


def client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app), base_url="http://test/v1")


async def test_coverage_then_reachability(district, stand_ins):
    events, _ = stand_ins
    await service.update_coverage(D)
    ids = await service.update_reachability(D)
    assert len(ids) == 8 and events == [("reachability.updated", {"asset_ids": [str(i) for i in ids]})]
    reply = await client().get("/reach/reachability", params={"district_id": D})
    items = [ReachabilityItem.model_validate(i) for i in reply.json()]
    assert reply.status_code == 200 and "X-CT-Stub" not in reply.headers
    assert len(items) == 8 and {i.best_fallback_channel.value for i in items} <= {"sms", "ivr", "qr_pwa"}
    r = [i.reporting_reachability for i in items]
    assert r == sorted(r) and all(i.below_threshold == (i.reporting_reachability < 0.5) for i in items)


async def test_map_layers_and_tiles(district, stand_ins):
    for layer in ("gap-map", "towers", "candidates", "habitations"):
        reply = await client().get(f"/reach/{layer}", params={"district_id": D, "limit": 50})
        assert reply.status_code == 200 and reply.json()["features"], layer
        if layer == "gap-map":
            found = {f["properties"]["evidence_status"] for f in reply.json()["features"]}
            assert found == {"unverified_gap"}  # M3-V12
    import math

    async with platform.transaction() as db:
        row = (await db.execute(text("SELECT avg(ST_X(geom)), avg(ST_Y(geom)) FROM demand_cells"))).one()
        for z in (8, 11, 13):
            tx = int((row[0] + 180) / 360 * 2**z)
            ty = int((1 - math.asinh(math.tan(math.radians(row[1]))) / math.pi) / 2 * 2**z)
            tile = await db.scalar(text("SELECT tiles_gap(:z, :x, :y)"), {"z": z, "x": tx, "y": ty})
            assert b"evidence_status" in tile and b"unverified_gap" in tile, z
        for view in ("towers", "candidates", "habitations", "blind_spots", "flow_edges"):
            await db.execute(text(f"SELECT * FROM tiles_{view} LIMIT 1"))


async def test_signal_sample_rules(district, stand_ins, monkeypatch):
    _, evidence = stand_ins
    lon, lat = (float(v) for v in to_lonlat(706_012, 1_466_018))
    body = dict(client_event_id="sample-0001", geom={"lon": lon, "lat": lat}, t="2026-12-19T10:44:31Z",
                bars_reported=0, consent_id=str(CONSENT))  # fmt: skip
    api = client()
    for bad in (REVOKED, uuid4()):
        refused = await api.post("/reach/signal-samples", json={**body, "consent_id": str(bad)})
        assert refused.status_code == 403
    first = await api.post("/reach/signal-samples", json=body)
    again = await api.post("/reach/signal-samples", json=body)
    assert (first.status_code, again.status_code) == (201, 200) and again.json()["status"] == "duplicate"
    assert len(evidence) == 1
    async with platform.transaction() as db:
        rows = (await db.execute(text("SELECT *, ST_X(geom) lon FROM signal_samples"))).mappings().all()
        assert len(rows) == 1 and rows[0]["t_bucket"].minute == 30 and rows[0]["lon"] != lon
        assert not any("user" in k or "rater" in k or "phone" in k for k in rows[0])

    async def broken(*_):
        raise RuntimeError

    monkeypatch.setattr(platform, "record_evidence", broken)
    with pytest.raises(RuntimeError):
        await api.post("/reach/signal-samples", json={**body, "client_event_id": "sample-0002"})
    async with platform.transaction() as db:
        assert await db.scalar(text("SELECT count(*) FROM signal_samples")) == 1  # nothing half-stored
    forget = {"params": {"consent_id": str(CONSENT)}}
    assert (await api.delete("/reach/signal-samples", **forget)).status_code == 409  # consent is still valid
    async with platform.transaction() as db:
        await db.execute(text("UPDATE consents SET revoked_at = now() WHERE id = :c"), {"c": CONSENT})
    assert (await api.delete("/reach/signal-samples", **forget)).status_code == 204
    async with platform.transaction() as db:
        left = (await db.execute(text("SELECT geom, t_bucket, cell_id FROM signal_samples"))).one()
        assert left == (None, None, None)


async def test_calibration_uses_field_samples(district, stand_ins):
    assert await service.calibrate(D) is None  # too few samples
    rng = np.random.default_rng(0)
    async with platform.transaction() as db:
        cells = await repo.load_cells(db, D)
        p = (await repo.load_coverage(db, D, cells)).basic
        worst = int(p.argmin())  # two volunteers find no signal here
        chosen = [worst, worst, *rng.choice(np.delete(np.arange(p.size), worst), 900, replace=False)]
        for i, c in enumerate(chosen):
            lon, lat = repo.cell_lonlat(cells.terrain.grid.cell_id(c))
            await db.execute(
                text("INSERT INTO signal_samples (client_event_id, cell_id, geom, works) VALUES (:e, :c,"
                     " ST_SetSRID(ST_MakePoint(:lon, :lat), 4326), :w)"),
                dict(e=f"c{i}", c=cells.terrain.grid.cell_id(c), lon=lon, lat=lat, w=i > 1 and bool(rng.random() < p[c] ** 2)),
            )  # fmt: skip
    scores = await service.calibrate(D)
    assert scores and scores["auc"] >= 0.75
    async with platform.transaction() as db:
        after = (await repo.load_coverage(db, D, cells)).basic
        measured = await db.scalars(
            text("SELECT cell_id FROM coverage_cells WHERE evidence_status = 'measured_gap' ORDER BY 1")
        )
        assert list(measured) == [cells.terrain.grid.cell_id(worst)]
    assert abs(after.mean() - (p**2).mean()) < abs(p.mean() - (p**2).mean())


async def test_tower_decision_from_the_database(district, stand_ins):
    events, _ = stand_ins
    body = dict(module="reach", problem="tower_siting", district_id=D, budget_inr=20_000_000, n_scenarios=20)
    api = client()
    decision_id = (await api.post("/decisions", json=body)).json()["decision_id"]
    card = DecisionCard.model_validate((await api.get(f"/decisions/{decision_id}")).json())
    assert card.actions and card.data_versions[0].dataset == f"reach_world:{D}"
    assert {b.name for b in card.baselines} == {"random", "largest_first", "village_count", "exact_ilp"}
    assert [e[0] for e in events] == ["decision.created", "voi.tasks_proposed"]
    tasks = (await api.get("/decisions/voi/tasks", params={"district_id": D})).json()
    score = [t["value_score"] for t in tasks]
    assert tasks and score == sorted(score, reverse=True)

    cell = tasks[0]["target_id"]  # a volunteer checks this place, and M2 becomes sure that it has no signal
    async with platform.transaction() as db:
        await db.execute(
            text("INSERT INTO belief_states VALUES ('cell', :c, 0.02, 0, 0.1, 9, now(), NULL)"), {"c": cell}
        )
    rerun = (await api.post(f"/decisions/{decision_id}/rerun?budget_inr=20000000")).json()["decision_id"]
    second = DecisionCard.model_validate((await api.get(f"/decisions/{rerun}")).json())
    assert second.data_versions != card.data_versions  # the new belief was used
    missing = (await api.post("/decisions", json={**body, "district_id": "nowhere"})).json()["decision_id"]
    reply = await api.get(f"/decisions/{missing}")
    assert reply.status_code == 422 and "nowhere" in reply.json()["detail"]


async def test_flow_routes_and_cascade_decision(district, stand_ins):
    async with platform.transaction() as db:
        nodes = [("tank", "tank", 1000, 2e6, 100), ("mid", "junction", 0, 1000, 100), ("out", "junction", 0, 0, 0),
                 ("side", "tank", 1000, 1e5, 20)]  # fmt: skip
        for i, (n, kind, storage, land, homes) in enumerate(nodes):
            await db.execute(
                text("INSERT INTO flow_nodes (id, district_id, kind, storage_m3, initial_m3, catchment_m2,"
                     " exposed_households, geom) VALUES (:n, :d, :k, :s, :s, :l, :h,"
                     " ST_SetSRID(ST_MakePoint(:lon, 13.2), 4326))"),
                dict(n=n, d=D, k=kind, s=storage, l=land, h=homes, lon=77 + i / 100),
            )  # fmt: skip
        for name, src, dst in (("up", "tank", "mid"), ("down", "mid", "out"), ("decoy", "side", "out")):
            await db.execute(
                text("INSERT INTO flow_edges (id, district_id, block_id, src, dst, capacity_q, repair_cost_inr,"
                     " displaced_households) VALUES (:i, :d, 'block-01', :a, :b, 50, 1000000, 2)"),
                dict(i=EDGES[name], d=D, a=src, b=dst),
            )  # fmt: skip
            await db.execute(
                text("INSERT INTO belief_states VALUES ('edge', :i, 0.05, 0, 0.2, 5, now(), NULL)"),
                {"i": str(EDGES[name])},
            )
    api = client()
    graph = (await api.get("/flow/graph", params={"district_id": D})).json()
    assert len(graph["nodes"]) == 4 and {e["p_blocked"] for e in graph["edges"]} == {0.95}
    edge = (await api.get(f"/flow/edges/{EDGES['up']}")).json()
    assert (edge["src"], edge["dst"]) == ("tank", "mid")
    assert (await api.get(f"/flow/edges/{uuid4()}")).status_code == 404

    storm = dict(district_id=D, rainfall_mm=[40] * 4)
    clear = (await api.post("/flow/simulate", json=storm)).json()
    closed = (await api.post("/flow/simulate", json={**storm, "blocked": {str(EDGES["up"]): 1}})).json()
    assert closed["flooded_m3"]["tank"] > clear["flooded_m3"]["tank"] and abs(closed["balance_error_m3"]) < 1e-6
    assert (await api.post("/flow/simulate", json={**storm, "blocked": {"zz": 1}})).status_code == 422
    assert (await api.post("/flow/simulate", json={**storm, "district_id": "nowhere"})).status_code == 404

    body = dict(module="flow", problem="cascade_repairs", district_id=D, budget_inr=2_000_000, harm_cap=4,
                n_scenarios=20)  # fmt: skip
    decision_id = (await api.post("/decisions", json=body)).json()["decision_id"]
    card = DecisionCard.model_validate((await api.get(f"/decisions/{decision_id}")).json())
    assert {a.candidate_id for a in card.actions} == {f"unit-{EDGES['up']}", f"unit-{EDGES['down']}"}
    assert card.harm <= 4 and {UUID(t.target_id) for t in card.pending_verification} <= set(EDGES.values())
