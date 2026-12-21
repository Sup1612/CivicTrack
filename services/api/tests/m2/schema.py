"""Minimal stand-ins for tables owned by M1/M3 (columns = the 'M2 read contract' in docs/02_CONTRACTS.md section 3).
Only used in tests so that M2 can be verified end-to-end before M1/M3 deliver their migrations."""
import sqlalchemy as sa

meta = sa.MetaData()
T = lambda: sa.DateTime(timezone=True)      # noqa: E731

blocks = sa.Table("blocks", meta, sa.Column("id", sa.String, primary_key=True), sa.Column("district_id", sa.String))
panchayats = sa.Table("panchayats", meta, sa.Column("id", sa.String, primary_key=True), sa.Column("block_id", sa.String))
assets = sa.Table("assets", meta, sa.Column("id", sa.String, primary_key=True), sa.Column("name", sa.String), sa.Column("panchayat_id", sa.String),
                  sa.Column("block_id", sa.String), sa.Column("install_date", T()), sa.Column("source_type", sa.String), sa.Column("asset_class", sa.String))
raters = sa.Table("raters", meta, sa.Column("id", sa.String, primary_key=True), sa.Column("rater_class", sa.String))
tickets = sa.Table("tickets", meta, sa.Column("id", sa.String, primary_key=True), sa.Column("asset_id", sa.String), sa.Column("state", sa.String),
                   sa.Column("fault_code", sa.String), sa.Column("severity", sa.Integer), sa.Column("priority", sa.Float), sa.Column("opened_at", T()),
                   sa.Column("sla_deadline", T()), sa.Column("escalation_level", sa.Integer, default=0), sa.Column("paused_h", sa.Float, default=0.0),
                   sa.Column("parts_wait_h", sa.Float, default=0.0), sa.Column("distance_m", sa.Float, default=0.0), sa.Column("delay_cause", sa.String),
                   sa.Column("delay_hours", sa.JSON))
ticket_events = sa.Table("ticket_events", meta, sa.Column("id", sa.Integer, primary_key=True, autoincrement=True), sa.Column("ticket_id", sa.String),
                         sa.Column("to_state", sa.String), sa.Column("at", T()))
assignments = sa.Table("assignments", meta, sa.Column("ticket_id", sa.String), sa.Column("technician_id", sa.String), sa.Column("solved_at", T()))
evidence = sa.Table("evidence", meta, sa.Column("id", sa.String, primary_key=True), sa.Column("kind", sa.String), sa.Column("ticket_id", sa.String),
                    sa.Column("asset_id", sa.String), sa.Column("edge_id", sa.String), sa.Column("cell_id", sa.String), sa.Column("rater_id", sa.String),
                    sa.Column("channel", sa.String), sa.Column("t", T()), sa.Column("vote", sa.String), sa.Column("value", sa.JSON),
                    sa.Column("integrity_weight", sa.Float), sa.Column("flags", sa.JSON), sa.Column("cluster_key", sa.String))
coverage_cells = sa.Table("coverage_cells", meta, sa.Column("cell_id", sa.String), sa.Column("operator", sa.String), sa.Column("p_model", sa.Float))
flow_edges = sa.Table("flow_edges", meta, sa.Column("id", sa.String, primary_key=True), sa.Column("recon_conf", sa.Float))
asset_context = sa.Table("asset_context", meta, sa.Column("asset_id", sa.String, primary_key=True), sa.Column("pop_served", sa.Float))
