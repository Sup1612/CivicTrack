"""OWNER: M1. READ-ONLY views of tables owned by M2/M3 (agreed columns from docs/02_CONTRACTS.md §3).
M1 code only SELECTs these. The real DDL is created by the m1 core migration (Sprint 0 empty DDL) and extended by
M2/M3 in their own Alembic branches. `foreign_metadata` is used by tests to create them on SQLite."""
from sqlalchemy import Boolean, Column, Float, Integer, MetaData, String, Table, Uuid

from app.core.db import JsonB, UtcDateTime

foreign_metadata = MetaData()

belief_states = Table(
    "belief_states", foreign_metadata,
    Column("object_kind", String(10), primary_key=True),
    Column("object_id", String(80), primary_key=True),
    Column("p_good", Float), Column("ci_low", Float), Column("ci_high", Float),
    Column("n_effective_votes", Float), Column("updated_at", UtcDateTime), Column("ledger_ref", String(80)),
)

# NOTE: on PostgreSQL the contract column is `nearest_signal_spot geometry(Point,4326)`; the *_lon/_lat columns
# exist only in the SQLite test schema. Always read through app.core.foreign_reads.asset_contexts().
asset_context = Table(
    "asset_context", foreign_metadata,
    Column("asset_id", Uuid, primary_key=True),
    Column("pop_served", Float), Column("deprivation_idx", Float), Column("reporting_reachability", Float),
    Column("best_fallback_channel", String(24)),
    Column("nearest_signal_spot_lon", Float), Column("nearest_signal_spot_lat", Float),
    Column("nearest_signal_spot_distance_m", Float), Column("updated_at", UtcDateTime),
)

decision_cards = Table(
    "decision_cards", foreign_metadata,
    Column("decision_id", Uuid, primary_key=True),
    Column("module", String(10)), Column("problem", String(30)),
    Column("request", JsonB), Column("card", JsonB),
    Column("ledger_entry_seq", Integer), Column("created_at", UtcDateTime),
)

audits = Table(
    "audits", foreign_metadata,
    Column("audit_id", Uuid, primary_key=True),
    Column("ticket_id", Uuid), Column("stratum", String(64)), Column("audit_kind", String(10)),
    Column("population", String(30)), Column("sampled_at", UtcDateTime), Column("audited_at", UtcDateTime),
    Column("auditor_id", Uuid), Column("still_broken", Boolean),
)

technician_scores = Table(
    "technician_scores", foreign_metadata,
    Column("technician_id", Uuid, primary_key=True), Column("score", Float), Column("updated_at", UtcDateTime),
    Column("detail", JsonB),
)
