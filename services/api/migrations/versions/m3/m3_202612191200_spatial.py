"""M3 tables and map layers.

M1's core migration may already have created some of these tables with a few agreed columns. So every table is
created only if it is missing, and every column is added only if it is missing. Columns that M1 made shorter or
optional get our type and default. Tables created here carry a comment, and only those are dropped again on
downgrade; M1's tables keep the extra columns until M1's own downgrade drops them.
"""

from alembic import op

revision = "m3_202612191200_spatial"  # Alembic stores at most 32 characters
down_revision = None
branch_labels = ("m3",)
depends_on = ("m1_202612150001_core", "m2_202612201000")  # tiles_flow_edges joins M2's belief_states

MARK = "created by m3_202612191200"
NOW = "timestamptz NOT NULL DEFAULT now()"

# table -> (primary key column(s), other columns)
TABLES: dict[str, tuple[str, dict[str, str]]] = {
    "habitations": ("id text PRIMARY KEY", {
        "district_id": "text", "block_id": "text", "name": "text", "cell_id": "text",
        "geom": "geometry(Point, 4326)", "population": "float8 NOT NULL DEFAULT 0",
        "deprivation_idx": "float8 NOT NULL DEFAULT 0", "updated_at": NOW,
    }),
    "demand_cells": ("cell_id text PRIMARY KEY", {
        "district_id": "text", "geom": "geometry(Point, 4326)", "population": "float8 NOT NULL DEFAULT 0",
        "deprivation_idx": "float8 NOT NULL DEFAULT 0", "criticality": "float8 NOT NULL DEFAULT 0",
        "elevation_m": "float8", "land_cover": "int", "updated_at": NOW,
    }),
    "towers": ("id text PRIMARY KEY", {
        "district_id": "text", "operator": "text", "techs": "text[] NOT NULL DEFAULT '{}'",
        "sources": "text[] NOT NULL DEFAULT '{}'", "geom": "geometry(Point, 4326)", "height_m": "float8",
        "rsrp_eirp_dbm": "float8", "frequency_mhz": "float8", "conf": "float8 NOT NULL DEFAULT 0.5",
        "updated_at": NOW,
    }),
    "candidate_sites": ("id text PRIMARY KEY", {
        "district_id": "text", "block_id": "text", "label": "text", "origin": "text", "site_type": "text",
        "geom": "geometry(Point, 4326)", "cost_inr": "bigint NOT NULL DEFAULT 0", "updated_at": NOW,
    }),
    "coverage_cells": (
        "cell_id text NOT NULL, operator text NOT NULL, service text NOT NULL, PRIMARY KEY (cell_id, operator, service)",
        {
            "cell_id": "text", "operator": "text", "service": "text", "p_model": "float8", "p_calibrated": "float8",
            "evidence_status": "text", "updated_at": NOW,
        },
    ),
    "asset_context": ("asset_id uuid PRIMARY KEY", {
        "district_id": "text", "pop_served": "float8", "deprivation_idx": "float8",
        "reporting_reachability": "float8", "best_fallback_channel": "text",
        "nearest_signal_spot": "geometry(Point, 4326)", "nearest_signal_spot_distance_m": "float8",
        "updated_at": NOW,
    }),
    "signal_samples": ("id uuid PRIMARY KEY DEFAULT gen_random_uuid()", {
        "client_event_id": "text", "cell_id": "text", "geom": "geometry(Point, 4326)", "gps_accuracy_m": "float8",
        "t_bucket": "timestamptz", "operator": "text", "tech": "text", "rsrp_dbm": "float8", "bars_reported": "int",
        "rtt_ms": "float8", "effective_type": "text", "device_class": "text", "consent_id": "uuid",
        "asset_id": "uuid", "works": "boolean", "received_at": NOW,
    }),
    "flow_nodes": ("id text PRIMARY KEY", {
        "district_id": "text", "kind": "text", "geom": "geometry(Point, 4326)",
        "storage_m3": "float8 NOT NULL DEFAULT 0", "initial_m3": "float8 NOT NULL DEFAULT 0",
        "catchment_m2": "float8 NOT NULL DEFAULT 0", "surface_m2": "float8 NOT NULL DEFAULT 0",
        "draw_m3_per_h": "float8 NOT NULL DEFAULT 0", "curve_number": "float8 NOT NULL DEFAULT 75",
        "exposed_households": "int NOT NULL DEFAULT 0", "updated_at": NOW,
    }),
    "flow_edges": ("id uuid PRIMARY KEY DEFAULT gen_random_uuid()", {
        "district_id": "text", "block_id": "text", "src": "text", "dst": "text", "geom": "geometry(LineString, 4326)",
        "capacity_q": "float8 NOT NULL DEFAULT 0", "recon_conf": "float8 NOT NULL DEFAULT 0.5",
        "repair_cost_inr": "bigint NOT NULL DEFAULT 0", "displaced_households": "float8 NOT NULL DEFAULT 0",
        "encroachment_m2": "float8 NOT NULL DEFAULT 0", "updated_at": NOW,
    }),
    "decision_cards": ("decision_id uuid PRIMARY KEY", {
        "module": "text", "problem": "text", "district_id": "text", "request": "jsonb", "card": "jsonb",
        "ledger_entry_seq": "bigint", "status": "text NOT NULL DEFAULT 'ready'", "error": "text", "created_at": NOW,
    }),
    "scenario_runs": ("id uuid PRIMARY KEY DEFAULT gen_random_uuid()", {
        "decision_id": "uuid", "scenario_key": "text", "n_scenarios": "int", "seed": "bigint", "seconds": "float8", "created_at": NOW,
    }),
}  # fmt: skip

INDEXES = {
    "m3_demand_cells_district": "demand_cells (district_id)",
    "m3_demand_cells_geom": "demand_cells USING gist (geom)",
    "m3_towers_geom": "towers USING gist (geom)",
    "m3_signal_samples_cell": "signal_samples (cell_id)",
    "m3_signal_samples_consent": "signal_samples (consent_id)",
    "m3_decision_cards_district": "decision_cards (district_id, problem, created_at DESC)",
}

P_SIGNAL = "COALESCE(v.p_calibrated, v.p_model)"
VIEWS = {
    "tiles_towers": "SELECT id, operator, array_to_string(techs, ',') techs, conf, geom FROM towers",
    "tiles_candidates": "SELECT id, label, block_id, site_type, cost_inr, geom FROM candidate_sites",
    "tiles_habitations": f"""SELECT h.id, h.name, h.population, {P_SIGNAL} p_signal, h.geom FROM habitations h
        LEFT JOIN coverage_cells v ON v.cell_id = h.cell_id AND v.operator = 'any' AND v.service = 'basic'""",
    "tiles_blind_spots": """SELECT c.asset_id, c.reporting_reachability, c.best_fallback_channel,
        c.nearest_signal_spot_distance_m, a.geom FROM asset_context c JOIN assets a ON a.id = c.asset_id
        WHERE c.reporting_reachability < 0.5""",
    "tiles_flow_edges": """SELECT e.id, e.src, e.dst, e.capacity_q, e.recon_conf, 1 - b.p_good p_blocked, e.geom
        FROM flow_edges e LEFT JOIN belief_states b ON b.object_kind = 'edge' AND b.object_id = e.id::text""",
}

# Martin publishes a function (z, x, y) like a view. Only a function can merge cells when the map is zoomed out:
# 2 km squares up to zoom 9, 500 m squares up to zoom 11, then the original 100 m cells.
TILES_GAP = f"""
CREATE FUNCTION tiles_gap(z integer, x integer, y integer) RETURNS bytea LANGUAGE sql STABLE PARALLEL SAFE AS $$
WITH size AS (SELECT CASE WHEN z <= 9 THEN 2000 WHEN z <= 11 THEN 500 ELSE 100 END m),
box AS (SELECT ST_TileEnvelope(z, x, y) tile),
cells AS (
    SELECT floor(ST_X(p) / m) cx, floor(ST_Y(p) / m) cy, m, population, p_signal, evidence_status
    FROM (
        SELECT ST_Transform(c.geom, 32643) p, c.population, {P_SIGNAL} p_signal, v.evidence_status
        FROM demand_cells c JOIN coverage_cells v
            ON v.cell_id = c.cell_id AND v.operator = 'any' AND v.service = 'basic', box, size
        -- one square more on every side, so that squares on a tile border are the same in both tiles
        WHERE c.geom && ST_Transform(ST_Expand(tile, 2 * m), 4326)
    ) near, size
),
squares AS (
    SELECT ST_MakeEnvelope(cx * m, cy * m, (cx + 1) * m, (cy + 1) * m, 32643) square, avg(p_signal) p_signal,
        sum(population) population,
        sum(population * (1 - p_signal)) FILTER (WHERE p_signal < 0.5) unmet_population,
        CASE WHEN bool_or(evidence_status = 'measured_gap') THEN 'measured_gap' ELSE 'unverified_gap' END evidence_status
    FROM cells GROUP BY cx, cy, m HAVING bool_or(p_signal < 0.5)
),
shapes AS (
    SELECT ST_AsMVTGeom(ST_Transform(square, 3857), tile) geom, p_signal, population, unmet_population, evidence_status
    FROM squares, box WHERE ST_Transform(square, 3857) && tile
)
SELECT ST_AsMVT(shapes, 'tiles_gap') FROM shapes WHERE geom IS NOT NULL
$$"""


def _match_existing_column(table: str, name: str, kind: str) -> None:
    """Widen a column M1 created (varchar -> text, integer -> bigint) and give it our default."""
    sql_type = kind.split(" ")[0]
    if sql_type in ("text", "bigint"):
        op.execute(f"ALTER TABLE {table} ALTER COLUMN {name} TYPE {sql_type}")
    if " NOT NULL DEFAULT " in kind:
        default = kind.split(" NOT NULL DEFAULT ")[1]
        op.execute(f"UPDATE {table} SET {name} = {default} WHERE {name} IS NULL")
        op.execute(f"ALTER TABLE {table} ALTER COLUMN {name} SET DEFAULT {default}, ALTER COLUMN {name} SET NOT NULL")


def upgrade() -> None:
    for table, (key, columns) in TABLES.items():
        op.execute(
            f"DO $do$ BEGIN IF to_regclass('public.{table}') IS NULL THEN"
            f" CREATE TABLE {table} ({key}); COMMENT ON TABLE {table} IS '{MARK}'; END IF; END $do$"
        )
        for name, kind in columns.items():
            op.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {name} {kind}")
            _match_existing_column(table, name, kind)
    for table in ("signal_samples", "flow_edges", "scenario_runs"):
        op.execute(f"ALTER TABLE {table} ALTER COLUMN id SET DEFAULT gen_random_uuid()")
    # One row per service (calls and SMS, or internet), so the service belongs to the key.
    op.execute("UPDATE coverage_cells SET service = 'basic' WHERE service IS NULL")
    op.execute("ALTER TABLE coverage_cells DROP CONSTRAINT IF EXISTS coverage_cells_pkey")
    op.execute("ALTER TABLE coverage_cells ADD PRIMARY KEY (cell_id, operator, service)")
    op.execute("CREATE UNIQUE INDEX IF NOT EXISTS m3_signal_samples_event ON signal_samples (client_event_id)")
    for name, target in INDEXES.items():
        op.execute(f"CREATE INDEX IF NOT EXISTS {name} ON {target}")
    for name, query in VIEWS.items():
        op.execute(f"CREATE VIEW {name} AS {query}")
    op.execute(TILES_GAP)


def downgrade() -> None:
    op.execute("DROP FUNCTION IF EXISTS tiles_gap(integer, integer, integer)")
    for name in VIEWS:
        op.execute(f"DROP VIEW IF EXISTS {name}")
    for name in ["m3_signal_samples_event", *INDEXES]:
        op.execute(f"DROP INDEX IF EXISTS {name}")
    for table in TABLES:
        op.execute(
            f"DO $do$ BEGIN IF obj_description(to_regclass('public.{table}')) = '{MARK}' THEN"
            f" DROP TABLE {table}; END IF; END $do$"
        )
