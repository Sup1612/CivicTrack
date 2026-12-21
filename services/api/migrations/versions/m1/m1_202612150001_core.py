"""m1 core: every table in docs/02_CONTRACTS.md §3 (M2/M3 tables as agreed-column DDL so FKs work from day 3),
PostGIS generated geometry columns, monthly evidence partitions, append-only ledger trigger, outbox, KPI views,
Martin view tiles_assets.

Revision ID: m1_202612150001_core
Revises:
Create Date: 2026-12-15 00:01
"""
from alembic import op

revision = "m1_202612150001_core"
down_revision = None
branch_labels = ("m1",)
depends_on = None

GEOM = "geometry(Point,4326) GENERATED ALWAYS AS (ST_SetSRID(ST_MakePoint({x}, {y}), 4326)) STORED"

M1_DDL = f"""
CREATE EXTENSION IF NOT EXISTS postgis;

CREATE TABLE districts (id varchar(64) PRIMARY KEY, name varchar(200) NOT NULL);
CREATE TABLE blocks (id varchar(64) PRIMARY KEY, district_id varchar(64) NOT NULL REFERENCES districts(id),
  name varchar(200) NOT NULL);
CREATE INDEX ix_blocks_district_id ON blocks(district_id);
CREATE TABLE panchayats (id varchar(64) PRIMARY KEY, block_id varchar(64) NOT NULL REFERENCES blocks(id),
  district_id varchar(64) NOT NULL REFERENCES districts(id), name varchar(200) NOT NULL);
CREATE INDEX ix_panchayats_block_id ON panchayats(block_id);
CREATE INDEX ix_panchayats_district_id ON panchayats(district_id);

CREATE TABLE users (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), username varchar(120) NOT NULL UNIQUE, password_hash text,
  role varchar(40) NOT NULL, full_name varchar(200) NOT NULL DEFAULT '',
  district_id varchar(64) REFERENCES districts(id), block_id varchar(64) REFERENCES blocks(id),
  panchayat_id varchar(64) REFERENCES panchayats(id), home_lon double precision, home_lat double precision,
  geom {GEOM.format(x="home_lon", y="home_lat")},
  is_active boolean NOT NULL DEFAULT true, created_at timestamptz NOT NULL DEFAULT now());
CREATE INDEX ix_users_role ON users(role);
CREATE INDEX ix_users_geom ON users USING gist(geom);

CREATE TABLE raters (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), rater_class varchar(40) NOT NULL DEFAULT 'citizen',
  phone_enc bytea, phone_hash varchar(64), phone_prefix varchar(6), panchayat_id varchar(64) REFERENCES panchayats(id),
  preferred_lang varchar(5) NOT NULL DEFAULT 'kn', consent_publish boolean NOT NULL DEFAULT false,
  created_at timestamptz NOT NULL DEFAULT now(), last_seen_at timestamptz NOT NULL DEFAULT now());
CREATE INDEX ix_raters_phone_hash ON raters(phone_hash);
COMMENT ON COLUMN raters.phone_enc IS 'AES-GCM nonce||ciphertext; deleted by retention_job; never log';

CREATE TABLE devices (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), device_key_hash varchar(64) NOT NULL UNIQUE,
  rater_id uuid REFERENCES raters(id), created_at timestamptz NOT NULL DEFAULT now());
CREATE INDEX ix_devices_rater_id ON devices(rater_id);

CREATE TABLE consents (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), rater_id uuid REFERENCES raters(id),
  device_id uuid REFERENCES devices(id),
  purpose varchar(20) NOT NULL CHECK (purpose IN ('report','signal_sample','photo')),
  given_at timestamptz NOT NULL DEFAULT now(), text_version varchar(20) NOT NULL, revoked_at timestamptz,
  CHECK (rater_id IS NOT NULL OR device_id IS NOT NULL));
CREATE INDEX ix_consents_rater_id ON consents(rater_id);
CREATE INDEX ix_consents_device_id ON consents(device_id);

CREATE TABLE assets (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  asset_class varchar(30) NOT NULL CHECK (asset_class IN ('water_atm','handpump','streetlight','toilet')),
  name varchar(200) NOT NULL, lon double precision NOT NULL, lat double precision NOT NULL,
  geom {GEOM.format(x="lon", y="lat")},
  install_date timestamptz, district_id varchar(64) NOT NULL REFERENCES districts(id),
  block_id varchar(64) NOT NULL REFERENCES blocks(id), panchayat_id varchar(64) NOT NULL REFERENCES panchayats(id),
  source_type varchar(40), source_ref varchar(80), short_code varchar(6) NOT NULL UNIQUE,
  ivr_digits varchar(6) NOT NULL, created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now());
CREATE INDEX ix_assets_geom ON assets USING gist(geom);
CREATE INDEX ix_assets_panchayat_id ON assets(panchayat_id);
CREATE INDEX ix_assets_block_id ON assets(block_id);
CREATE INDEX ix_assets_district_id ON assets(district_id);
CREATE INDEX ix_assets_asset_class ON assets(asset_class);
CREATE INDEX ix_assets_ivr_digits ON assets(ivr_digits);

CREATE TABLE technicians (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), user_id uuid REFERENCES users(id), name varchar(200) NOT NULL,
  skills text[] NOT NULL DEFAULT '{{}}', home_lon double precision NOT NULL, home_lat double precision NOT NULL,
  geom {GEOM.format(x="home_lon", y="home_lat")},
  capacity integer NOT NULL DEFAULT 4, block_id varchar(64) REFERENCES blocks(id),
  spare_part_wait_h double precision NOT NULL DEFAULT 0, active boolean NOT NULL DEFAULT true);
CREATE INDEX ix_technicians_user_id ON technicians(user_id);
CREATE INDEX ix_technicians_geom ON technicians USING gist(geom);

CREATE TABLE media_objects (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), status varchar(20) NOT NULL DEFAULT 'pending',
  original_key varchar(200), object_key varchar(200), thumb_key varchar(200), content_type varchar(40),
  sha256 varchar(64), blurred boolean NOT NULL DEFAULT false, faces_blurred integer NOT NULL DEFAULT 0,
  exif_stripped boolean NOT NULL DEFAULT false, consent_id uuid REFERENCES consents(id), uploaded_by varchar(80),
  reject_reason text, created_at timestamptz NOT NULL DEFAULT now());
CREATE INDEX ix_media_objects_sha256 ON media_objects(sha256);
CREATE INDEX ix_media_objects_consent_id ON media_objects(consent_id);

CREATE TABLE tickets (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), asset_id uuid NOT NULL REFERENCES assets(id),
  district_id varchar(64) NOT NULL, block_id varchar(64) NOT NULL, panchayat_id varchar(64) NOT NULL,
  state varchar(24) NOT NULL CHECK (state IN ('REPORTED','TRIAGED','ASSIGNED','IN_REPAIR','CLAIMED_FIXED',
    'VERIFYING','VERIFIED_CLOSED','REOPENED','UNVERIFIED_CLOSED')),
  fault_code varchar(24) NOT NULL, severity integer NOT NULL CHECK (severity BETWEEN 1 AND 5),
  priority double precision NOT NULL DEFAULT 0, opened_at timestamptz NOT NULL, sla_deadline timestamptz NOT NULL,
  stage varchar(16) NOT NULL DEFAULT 'triage', stage_deadline timestamptz,
  escalation_level integer NOT NULL DEFAULT 0 CHECK (escalation_level BETWEEN 0 AND 3),
  overdue boolean NOT NULL DEFAULT false, delay_cause varchar(16) NOT NULL DEFAULT 'none', delay_reason text,
  delay_started_at timestamptz, paused_h double precision NOT NULL DEFAULT 0,
  delay_hours_by_cause jsonb NOT NULL DEFAULT '{{}}',
  assigned_technician_id uuid REFERENCES technicians(id), claimed_by_technician_id uuid, reporter_rater_id uuid,
  triaged_at timestamptz, assigned_at timestamptz, accepted_at timestamptz, claimed_at timestamptz,
  window_ends_at timestamptz, closed_at timestamptz, closure_ledger_seq integer,
  version integer NOT NULL DEFAULT 1);
CREATE INDEX ix_tickets_asset_id ON tickets(asset_id);
CREATE INDEX ix_tickets_state_panchayat ON tickets(state, panchayat_id);
CREATE INDEX ix_tickets_state ON tickets(state);
CREATE INDEX ix_tickets_district_id ON tickets(district_id);
CREATE INDEX ix_tickets_block_id ON tickets(block_id);
CREATE INDEX ix_tickets_panchayat_id ON tickets(panchayat_id);
CREATE INDEX ix_tickets_overdue ON tickets(overdue) WHERE overdue;
CREATE INDEX ix_tickets_assigned_technician_id ON tickets(assigned_technician_id);
CREATE INDEX ix_tickets_reporter_rater_id ON tickets(reporter_rater_id);
CREATE INDEX ix_tickets_window ON tickets(window_ends_at) WHERE state = 'VERIFYING';
CREATE UNIQUE INDEX uq_tickets_one_open_per_asset ON tickets(asset_id)
  WHERE state NOT IN ('VERIFIED_CLOSED','UNVERIFIED_CLOSED');

-- ticket_events kept unpartitioned: (ticket_id, event_key) must be globally unique (idempotent transitions);
-- BRIN on `at` keeps time-range scans cheap at state scale.
CREATE TABLE ticket_events (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), ticket_id uuid NOT NULL REFERENCES tickets(id),
  seq integer NOT NULL, event_key varchar(120) NOT NULL, kind varchar(32) NOT NULL, from_state varchar(24),
  to_state varchar(24) NOT NULL, actor varchar(80), reason text, payload jsonb NOT NULL DEFAULT '{{}}',
  at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT uq_ticket_events_key UNIQUE (ticket_id, event_key));
CREATE INDEX ix_ticket_events_ticket_id ON ticket_events(ticket_id);
CREATE INDEX ix_ticket_events_at_brin ON ticket_events USING brin(at);

CREATE TABLE assignments (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), ticket_id uuid NOT NULL REFERENCES tickets(id),
  technician_id uuid NOT NULL REFERENCES technicians(id), cost double precision NOT NULL,
  solved_at timestamptz NOT NULL DEFAULT now(), solver_version varchar(40) NOT NULL,
  policy varchar(40) NOT NULL DEFAULT 'min_cost', explanation text);
CREATE INDEX ix_assignments_ticket_id ON assignments(ticket_id);
CREATE INDEX ix_assignments_technician_id ON assignments(technician_id);

-- evidence: monthly range partitions on received_at. client_event_id uniqueness lives in idempotency_keys.
CREATE TABLE evidence (
  id uuid NOT NULL DEFAULT gen_random_uuid(), client_event_id varchar(120) NOT NULL, kind varchar(30) NOT NULL,
  target_kind varchar(8) NOT NULL DEFAULT 'asset', ticket_id uuid, asset_id uuid, edge_id uuid, cell_id varchar(40),
  rater_id uuid, channel varchar(24) NOT NULL, lon double precision, lat double precision,
  geom {GEOM.format(x="lon", y="lat")},
  gps_accuracy_m double precision, t timestamptz NOT NULL, vote varchar(10), value jsonb NOT NULL DEFAULT '{{}}',
  media_ids text[] NOT NULL DEFAULT '{{}}', integrity_weight double precision NOT NULL
    CHECK (integrity_weight BETWEEN 0 AND 1),
  flags text[] NOT NULL DEFAULT '{{}}', cluster_key varchar(80), entered_by varchar(80), hash varchar(64) NOT NULL,
  received_at timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (id, received_at)) PARTITION BY RANGE (received_at);
CREATE TABLE evidence_default PARTITION OF evidence DEFAULT;
CREATE INDEX ix_evidence_ticket_kind ON evidence(ticket_id, kind);
CREATE INDEX ix_evidence_asset_t ON evidence(asset_id, t);
CREATE INDEX ix_evidence_rater_id ON evidence(rater_id);
CREATE INDEX ix_evidence_cell_id ON evidence(cell_id);
CREATE INDEX ix_evidence_client_event_id ON evidence(client_event_id);
CREATE INDEX ix_evidence_received_brin ON evidence USING brin(received_at);
CREATE INDEX ix_evidence_geom ON evidence USING gist(geom);

CREATE TABLE idempotency_keys (key varchar(120) PRIMARY KEY, scope varchar(30) NOT NULL DEFAULT 'evidence',
  ref_id uuid NOT NULL, created_at timestamptz NOT NULL DEFAULT now());

CREATE TABLE channel_messages (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), channel varchar(24) NOT NULL, direction varchar(8) NOT NULL,
  purpose varchar(30) NOT NULL DEFAULT 'general', rater_id uuid, ticket_id uuid, body_enc bytea, lang varchar(5),
  status varchar(16) NOT NULL DEFAULT 'queued', vendor varchar(24) NOT NULL DEFAULT 'sandbox', vendor_ref varchar(80),
  send_after timestamptz, created_at timestamptz NOT NULL DEFAULT now());
CREATE INDEX ix_channel_messages_rater_ticket ON channel_messages(rater_id, ticket_id);
CREATE INDEX ix_channel_messages_ticket_id ON channel_messages(ticket_id);
CREATE INDEX ix_channel_messages_created_at ON channel_messages(created_at);
CREATE INDEX ix_channel_messages_scheduled ON channel_messages(send_after) WHERE status = 'scheduled';

CREATE TABLE volunteer_tasks (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), kind varchar(24) NOT NULL, target_kind varchar(16) NOT NULL,
  target_id varchar(80) NOT NULL, lon double precision, lat double precision,
  geom {GEOM.format(x="lon", y="lat")},
  value_score double precision NOT NULL DEFAULT 0, cost_est_inr integer NOT NULL DEFAULT 0,
  created_by_decision_id uuid, audit_id uuid UNIQUE, ticket_id uuid, source_event_id varchar(64),
  status varchar(16) NOT NULL DEFAULT 'open', assigned_to uuid REFERENCES users(id), due_at timestamptz,
  result jsonb NOT NULL DEFAULT '{{}}', completed_at timestamptz, created_at timestamptz NOT NULL DEFAULT now(),
  note text);
CREATE INDEX ix_volunteer_tasks_assigned_to ON volunteer_tasks(assigned_to);
CREATE INDEX ix_volunteer_tasks_geom ON volunteer_tasks USING gist(geom);

CREATE TABLE ledger_entries (
  seq integer PRIMARY KEY, kind varchar(40) NOT NULL, ref_id varchar(120) NOT NULL, payload_bytes bytea NOT NULL,
  payload_hash varchar(64) NOT NULL, prev_hash varchar(64) NOT NULL, hash varchar(64) NOT NULL UNIQUE,
  created_at timestamptz NOT NULL DEFAULT now());
CREATE INDEX ix_ledger_entries_kind ON ledger_entries(kind);
CREATE INDEX ix_ledger_entries_ref_id ON ledger_entries(ref_id);
CREATE FUNCTION ct_ledger_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION 'ledger_entries is append-only (% blocked)', TG_OP; END $$;
CREATE TRIGGER ledger_no_update BEFORE UPDATE OR DELETE ON ledger_entries
  FOR EACH ROW EXECUTE FUNCTION ct_ledger_append_only();
CREATE TRIGGER ledger_no_truncate BEFORE TRUNCATE ON ledger_entries
  FOR EACH STATEMENT EXECUTE FUNCTION ct_ledger_append_only();

CREATE TABLE data_versions (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), dataset varchar(120) NOT NULL, version varchar(80) NOT NULL,
  licence varchar(120), source_url text, sha256 varchar(64) NOT NULL, fetched_at timestamptz NOT NULL DEFAULT now(),
  ledger_seq integer, CONSTRAINT uq_data_versions UNIQUE (dataset, version));

CREATE TABLE evidence_packs (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), ref_id varchar(120) NOT NULL, ledger_from_seq integer NOT NULL,
  ledger_to_seq integer NOT NULL, sha256 varchar(64) NOT NULL, created_by varchar(80),
  created_at timestamptz NOT NULL DEFAULT now());
CREATE INDEX ix_evidence_packs_ref_id ON evidence_packs(ref_id);

CREATE TABLE outbox (
  id bigserial PRIMARY KEY, event_id varchar(36) NOT NULL UNIQUE, name varchar(60) NOT NULL,
  payload jsonb NOT NULL, aggregate_id varchar(80), trace_id varchar(64),
  occurred_at timestamptz NOT NULL DEFAULT now(), published_at timestamptz, stream_id varchar(40));
CREATE INDEX ix_outbox_unpublished ON outbox(id) WHERE published_at IS NULL;
CREATE INDEX ix_outbox_aggregate_id ON outbox(aggregate_id);

CREATE TABLE processed_events (member varchar(8) NOT NULL, event_id varchar(36) NOT NULL, name varchar(60) NOT NULL,
  processed_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY (member, event_id));

CREATE TABLE staff_access_log (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(), user_id uuid REFERENCES users(id), role varchar(40) NOT NULL,
  method varchar(8) NOT NULL, path varchar(300) NOT NULL, status integer NOT NULL,
  at timestamptz NOT NULL DEFAULT now());
CREATE INDEX ix_staff_access_log_at ON staff_access_log USING brin(at);
CREATE INDEX ix_staff_access_log_user_id ON staff_access_log(user_id);

CREATE VIEW tiles_assets AS SELECT id, asset_class, name, short_code, panchayat_id, block_id, geom FROM assets;
"""

# Sprint-0 DDL for tables OWNED BY M2/M3 (agreed columns only). Owners extend them in their own branches.
FOREIGN_DDL = """
CREATE TABLE belief_states (object_kind varchar(10) NOT NULL, object_id varchar(80) NOT NULL,
  p_good double precision NOT NULL, ci_low double precision NOT NULL, ci_high double precision NOT NULL,
  n_effective_votes double precision NOT NULL DEFAULT 0, updated_at timestamptz NOT NULL DEFAULT now(),
  ledger_ref varchar(80), PRIMARY KEY (object_kind, object_id));
CREATE TABLE rater_reliability (rater_id uuid PRIMARY KEY REFERENCES raters(id), tpr double precision,
  fpr double precision, n_votes integer NOT NULL DEFAULT 0, updated_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE solicitations (id uuid PRIMARY KEY, ticket_id uuid REFERENCES tickets(id), rater_id uuid,
  kind varchar(24), priority double precision, created_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE audits (audit_id uuid PRIMARY KEY, ticket_id uuid REFERENCES tickets(id), stratum varchar(64),
  audit_kind varchar(10) CHECK (audit_kind IN ('random','targeted')), population varchar(30),
  sampled_at timestamptz, audited_at timestamptz, auditor_id uuid, still_broken boolean);
CREATE TABLE audit_certificates (id uuid PRIMARY KEY, scope varchar(120), population varchar(30), n_audits integer,
  n_false_closures integer, upper_bound double precision, confidence double precision, method varchar(30),
  computed_at timestamptz, ledger_ref varchar(80));
CREATE TABLE technician_scores (technician_id uuid PRIMARY KEY REFERENCES technicians(id), score double precision,
  updated_at timestamptz, detail jsonb);
CREATE TABLE asset_hazards (asset_id uuid PRIMARY KEY REFERENCES assets(id), model varchar(40), params jsonb,
  updated_at timestamptz);

CREATE TABLE habitations (id varchar(80) PRIMARY KEY, pop integer, deprivation_idx double precision,
  panchayat_id varchar(64), block_id varchar(64), geom geometry(Geometry,4326));
CREATE TABLE asset_context (asset_id uuid PRIMARY KEY REFERENCES assets(id), pop_served double precision,
  deprivation_idx double precision, reporting_reachability double precision, best_fallback_channel varchar(24),
  nearest_signal_spot geometry(Point,4326), nearest_signal_spot_distance_m double precision,
  updated_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE demand_cells (cell_id varchar(40) PRIMARY KEY, w double precision, geom geometry(Geometry,4326));
CREATE TABLE towers (id varchar(80) PRIMARY KEY, operator varchar(40), tech varchar(10), source varchar(40),
  conf double precision, geom geometry(Point,4326));
CREATE TABLE candidate_sites (id varchar(80) PRIMARY KEY, cost_inr integer, block_id varchar(64),
  geom geometry(Point,4326));
CREATE TABLE coverage_cells (cell_id varchar(40) NOT NULL, operator varchar(40) NOT NULL, tech varchar(10),
  p_model double precision, geom geometry(Geometry,4326), PRIMARY KEY (cell_id, operator));
CREATE TABLE signal_samples (id uuid PRIMARY KEY, client_event_id varchar(120) UNIQUE, consent_id uuid
  REFERENCES consents(id), cell_id varchar(40), t timestamptz, operator varchar(40), tech varchar(10),
  rsrp_dbm double precision, bars_reported integer, rtt_ms double precision, effective_type varchar(10),
  device_class varchar(20), asset_id uuid, geom geometry(Point,4326));
CREATE TABLE flow_nodes (id varchar(80) PRIMARY KEY, kind varchar(16), storage_m3 double precision,
  geom geometry(Point,4326));
CREATE TABLE flow_edges (id uuid PRIMARY KEY, src varchar(80) REFERENCES flow_nodes(id),
  dst varchar(80) REFERENCES flow_nodes(id), capacity_q double precision, recon_conf double precision,
  geom geometry(LineString,4326));
CREATE TABLE decision_cards (decision_id uuid PRIMARY KEY, module varchar(10), problem varchar(30), request jsonb,
  card jsonb, ledger_entry_seq integer REFERENCES ledger_entries(seq), created_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE scenario_runs (id uuid PRIMARY KEY, decision_id uuid REFERENCES decision_cards(decision_id),
  n_scenarios integer, seed integer, created_at timestamptz NOT NULL DEFAULT now());
"""

MV_TEMPLATE = """
CREATE MATERIALIZED VIEW {view} AS
WITH t AS (
  SELECT * FROM tickets
  WHERE opened_at >= now() - interval '90 days' OR state NOT IN ('VERIFIED_CLOSED','UNVERIFIED_CLOSED')
), a AS (SELECT {col} AS scope_id, count(*) AS n_assets FROM assets GROUP BY {col}),
rec AS (
  SELECT scope_id, array_agg(DISTINCT asset_id) AS assets FROM (
    SELECT {col} AS scope_id, asset_id FROM tickets WHERE opened_at >= now() - interval '90 days'
    GROUP BY {col}, asset_id, fault_code HAVING count(*) >= 3) x GROUP BY scope_id
), k AS (
  SELECT {col} AS scope_id,
    count(*) FILTER (WHERE state NOT IN ('VERIFIED_CLOSED','UNVERIFIED_CLOSED')) AS active,
    count(*) FILTER (WHERE overdue AND state NOT IN ('VERIFIED_CLOSED','UNVERIFIED_CLOSED')) AS overdue,
    avg(EXTRACT(EPOCH FROM (closed_at - opened_at)) / 3600.0) FILTER (WHERE state = 'VERIFIED_CLOSED') AS mttr_h,
    count(*) FILTER (WHERE state = 'VERIFIED_CLOSED') AS n_verified,
    count(*) FILTER (WHERE state = 'UNVERIFIED_CLOSED') AS n_unverified,
    sum(GREATEST(EXTRACT(EPOCH FROM (COALESCE(closed_at, now()) - GREATEST(opened_at, now() - interval '30 days'))),
                 0) / 3600.0) AS down_h,
    sum(COALESCE((delay_hours_by_cause->>'parts')::float, 0)) AS parts_h,
    sum(COALESCE((delay_hours_by_cause->>'budget')::float, 0)) AS budget_h,
    sum(COALESCE((delay_hours_by_cause->>'access')::float, 0)) AS access_h,
    sum(COALESCE((delay_hours_by_cause->>'power')::float, 0)) AS power_h,
    sum(COALESCE((delay_hours_by_cause->>'technician')::float, 0)) AS technician_h
  FROM t GROUP BY {col}
)
SELECT a.scope_id, a.n_assets,
  COALESCE(k.active, 0) AS active, COALESCE(k.overdue, 0) AS overdue, k.mttr_h,
  COALESCE(k.n_verified, 0) AS n_verified, COALESCE(k.n_unverified, 0) AS n_unverified,
  CASE WHEN COALESCE(k.n_verified, 0) + COALESCE(k.n_unverified, 0) > 0
       THEN k.n_verified::float / (k.n_verified + k.n_unverified) END AS verified_closure_rate,
  100.0 * COALESCE(k.down_h, 0) / NULLIF(a.n_assets * 720.0, 0) AS downtime_pct,
  k.parts_h, k.budget_h, k.access_h, k.power_h, k.technician_h,
  rec.assets AS recurring_failure_assets, now() AS refreshed_at
FROM a LEFT JOIN k USING (scope_id) LEFT JOIN rec USING (scope_id);
CREATE UNIQUE INDEX {view}_pk ON {view} (scope_id);
"""


def _partitions() -> str:
    out = []
    for y in (2026, 2027):
        for m in range(1, 13):
            y2, m2 = (y + 1, 1) if m == 12 else (y, m + 1)
            out.append(f"CREATE TABLE evidence_{y}{m:02d} PARTITION OF evidence "
                       f"FOR VALUES FROM ('{y}-{m:02d}-01') TO ('{y2}-{m2:02d}-01');")
    return "\n".join(out)


def upgrade() -> None:
    op.execute(M1_DDL)
    op.execute(_partitions())
    op.execute(FOREIGN_DDL)
    op.execute(MV_TEMPLATE.format(view="mv_panchayat_kpi", col="panchayat_id"))
    op.execute(MV_TEMPLATE.format(view="mv_district_kpi", col="district_id"))


def downgrade() -> None:
    op.execute("""
DROP MATERIALIZED VIEW IF EXISTS mv_district_kpi; DROP MATERIALIZED VIEW IF EXISTS mv_panchayat_kpi;
DROP VIEW IF EXISTS tiles_assets;
DROP TABLE IF EXISTS scenario_runs, decision_cards, flow_edges, flow_nodes, signal_samples, coverage_cells,
  candidate_sites, towers, demand_cells, asset_context, habitations, asset_hazards, technician_scores,
  audit_certificates, audits, solicitations, rater_reliability, belief_states CASCADE;
DROP TABLE IF EXISTS staff_access_log, processed_events, outbox, evidence_packs, data_versions CASCADE;
DROP TRIGGER IF EXISTS ledger_no_update ON ledger_entries; DROP TRIGGER IF EXISTS ledger_no_truncate ON ledger_entries;
DROP TABLE IF EXISTS ledger_entries CASCADE; DROP FUNCTION IF EXISTS ct_ledger_append_only();
DROP TABLE IF EXISTS volunteer_tasks, channel_messages, idempotency_keys, evidence, assignments, ticket_events,
  tickets, media_objects, technicians, assets, consents, devices, raters, users, panchayats, blocks, districts CASCADE;
""")
