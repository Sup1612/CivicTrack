"""OWNER: M2. Belief, verification, audit and scoring tables.

Revision ID: m2_202612201000
Branch: m2.   Depends on M1's core migration so that foreign keys to M1 tables may be added later.
"""
import sqlalchemy as sa
from alembic import op

revision = "m2_202612201000"
down_revision = None
branch_labels = ("m2",)
depends_on = "m1_202612150001_core"


def _tz() -> sa.DateTime:
    return sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table("belief_states",
        sa.Column("object_kind", sa.String(16), primary_key=True), sa.Column("object_id", sa.String(64), primary_key=True),
        sa.Column("p_good", sa.Float, nullable=False), sa.Column("ci_low", sa.Float, nullable=False), sa.Column("ci_high", sa.Float, nullable=False),
        sa.Column("n_effective_votes", sa.Float, nullable=False), sa.Column("updated_at", _tz(), nullable=False), sa.Column("ledger_ref", sa.String(64)))
    op.create_table("rater_reliability",
        sa.Column("rater_id", sa.String(36), primary_key=True), sa.Column("tpr", sa.Float, nullable=False), sa.Column("fpr", sa.Float, nullable=False),
        sa.Column("n_votes", sa.Integer, nullable=False), sa.Column("uninformative", sa.Boolean, nullable=False, server_default=sa.false()),
        sa.Column("method", sa.String(32), nullable=False), sa.Column("updated_at", _tz(), nullable=False))
    op.create_table("solicitations",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True), sa.Column("ticket_id", sa.String(36), nullable=False, index=True),
        sa.Column("rater_id", sa.String(36)), sa.Column("kind", sa.String(24), nullable=False), sa.Column("priority", sa.Float, nullable=False),
        sa.Column("status", sa.String(12), nullable=False, server_default="pending"), sa.Column("created_at", _tz(), nullable=False))
    op.create_table("verification_decisions",
        sa.Column("ticket_id", sa.String(36), primary_key=True), sa.Column("action", sa.String(16), nullable=False), sa.Column("p_good", sa.Float, nullable=False),
        sa.Column("n_effective_votes", sa.Float, nullable=False), sa.Column("decided_at", _tz(), nullable=False))
    op.create_table("asset_hazards",
        sa.Column("asset_id", sa.String(36), primary_key=True), sa.Column("model", sa.String(16), nullable=False), sa.Column("risk_30d", sa.Float, nullable=False),
        sa.Column("expected_downtime_days_if_fail", sa.Float, nullable=False), sa.Column("updated_at", _tz(), nullable=False))
    op.create_table("audits",
        sa.Column("audit_id", sa.String(36), primary_key=True), sa.Column("ticket_id", sa.String(48), nullable=False, unique=True, index=True),
        sa.Column("stratum", sa.String(64), nullable=False), sa.Column("audit_kind", sa.String(10), nullable=False), sa.Column("population", sa.String(24), nullable=False),
        sa.Column("sampled_at", _tz(), nullable=False), sa.Column("audited_at", _tz()), sa.Column("auditor_id", sa.String(36)),
        sa.Column("still_broken", sa.Boolean), sa.Column("sample_run_id", sa.String(36)))
    op.create_table("audit_certificates",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True), sa.Column("scope", sa.String(80), nullable=False, index=True),
        sa.Column("population", sa.String(24), nullable=False), sa.Column("n_audits", sa.Integer, nullable=False), sa.Column("n_false_closures", sa.Integer, nullable=False),
        sa.Column("upper_bound", sa.Float, nullable=False), sa.Column("confidence", sa.Float, nullable=False), sa.Column("method", sa.String(24), nullable=False),
        sa.Column("computed_at", _tz(), nullable=False), sa.Column("ledger_ref", sa.String(64)))
    op.create_table("audit_sample_runs",
        sa.Column("run_id", sa.String(36), primary_key=True), sa.Column("seed", sa.BigInteger, nullable=False), sa.Column("fraction", sa.Float, nullable=False),
        sa.Column("as_of", _tz(), nullable=False), sa.Column("n_pool", sa.Integer, nullable=False), sa.Column("n_selected", sa.Integer, nullable=False),
        sa.Column("ledger_ref", sa.String(64), nullable=False))
    op.create_table("technician_scores",
        sa.Column("technician_id", sa.String(36), primary_key=True), sa.Column("block_id", sa.String(64), nullable=False, index=True), sa.Column("n", sa.Integer, nullable=False),
        sa.Column("observed_rate", sa.Float, nullable=False), sa.Column("expected_rate", sa.Float, nullable=False), sa.Column("score", sa.Float, nullable=False),
        sa.Column("consent_publish", sa.Boolean, nullable=False, server_default=sa.false()), sa.Column("updated_at", _tz(), nullable=False))


def downgrade() -> None:
    for t in ("technician_scores", "audit_sample_runs", "audit_certificates", "audits", "asset_hazards", "verification_decisions", "solicitations", "rater_reliability", "belief_states"):
        op.drop_table(t)
