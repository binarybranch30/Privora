"""Workspace registry: actors, versioned rules, policy claims, workflows and durable tasks."""

import sqlalchemy as sa
from alembic import op

revision = "b7a1c2d3e4f5"
down_revision = "63ac450b32df"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "actors",
        sa.Column("id", sa.String(80), primary_key=True),
        sa.Column("display_name", sa.String(150), nullable=False),
        sa.Column("department", sa.String(80), nullable=False, server_default=""),
        sa.Column("title", sa.String(120), nullable=False, server_default=""),
        sa.Column("token_hash", sa.String(64), unique=True),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.create_table(
        "rule_versions",
        sa.Column("rule_id", sa.String(80), sa.ForeignKey("organization_rules.id"), primary_key=True),
        sa.Column("version", sa.Integer(), primary_key=True),
        sa.Column("summary", sa.Text(), nullable=False, server_default=""),
        sa.Column("requirements", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "policy_claims",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("version_id", sa.Integer(), sa.ForeignKey("policy_versions.id"), nullable=False, index=True),
        sa.Column("dimension", sa.String(24), nullable=False),
        sa.Column("value", sa.String(40)),
        sa.Column("quote", sa.Text(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
    )
    op.create_table(
        "workflows",
        sa.Column("id", sa.String(80), primary_key=True),
        sa.Column("name", sa.String(150), nullable=False),
        sa.Column("actor_id", sa.String(80), sa.ForeignKey("actors.id"), nullable=False, index=True),
        sa.Column("provider_id", sa.String(80), sa.ForeignKey("services.id"), nullable=False, index=True),
        sa.Column("operation", sa.String(64), nullable=False),
        sa.Column("processor", sa.String(40), nullable=False),
        sa.Column("rule_id", sa.String(80), sa.ForeignKey("organization_rules.id"), nullable=False),
        sa.Column("resource_ids", sa.JSON(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.create_table(
        "tasks",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("actor_id", sa.String(80), sa.ForeignKey("actors.id"), nullable=False, index=True),
        sa.Column("client_task_id", sa.String(80), nullable=False),
        sa.Column("workflow_id", sa.String(80), sa.ForeignKey("workflows.id"), nullable=False, index=True),
        sa.Column("resource_id", sa.String(80), sa.ForeignKey("live_resources.id"), nullable=False),
        sa.Column("provider_id", sa.String(80), sa.ForeignKey("services.id"), nullable=False, index=True),
        sa.Column("classification", sa.String(24), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, index=True),
        sa.Column("decision", sa.String(24)),
        sa.Column("reason", sa.String(64)),
        sa.Column("policy_change_id", sa.Integer(), sa.ForeignKey("policy_changes.id")),
        sa.Column("policy_version", sa.Integer()),
        sa.Column("rule_version", sa.Integer()),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("session_id", sa.String(36), index=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, index=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True)),
        sa.Column("delivered_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("actor_id", "client_task_id"),
    )
    op.create_table(
        "task_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("task_id", sa.String(36), sa.ForeignKey("tasks.id"), nullable=False, index=True),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False, index=True),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("decision", sa.String(24)),
        sa.Column("reason", sa.String(64)),
        sa.Column("policy_change_id", sa.Integer(), sa.ForeignKey("policy_changes.id")),
        sa.Column("policy_version", sa.Integer()),
        sa.Column("rule_version", sa.Integer()),
        sa.Column("trace", sa.JSON()),
    )
    op.create_table(
        "workload_sessions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("stopped_at", sa.DateTime(timezone=True)),
        sa.Column("rate_per_min", sa.Integer(), nullable=False, server_default="30"),
    )
    with op.batch_alter_table("services") as batch:
        batch.add_column(sa.Column("kind", sa.String(16), server_default="PROVIDER"))
        batch.add_column(sa.Column("approval_origin", sa.String(24)))
    with op.batch_alter_table("policy_versions") as batch:
        batch.add_column(sa.Column("claims_digest", sa.String(64)))
        batch.add_column(sa.Column("authorized_by", sa.String(24)))
        batch.add_column(sa.Column("authorized_at", sa.DateTime(timezone=True)))
    with op.batch_alter_table("policy_changes") as batch:
        batch.add_column(sa.Column("relevance", sa.String(16)))
        batch.add_column(sa.Column("carried_forward", sa.Boolean()))
    with op.batch_alter_table("organization_rules") as batch:
        batch.add_column(sa.Column("current_version", sa.Integer()))
    with op.batch_alter_table("live_sources") as batch:
        batch.add_column(sa.Column("fixture", sa.Boolean(), nullable=False, server_default=sa.false()))
    with op.batch_alter_table("live_resources") as batch:
        batch.add_column(sa.Column("source_kind", sa.String(16), nullable=False, server_default="GITHUB"))
        batch.add_column(sa.Column("title", sa.String(200)))
    with op.batch_alter_table("analyzer_receipts") as batch:
        batch.add_column(sa.Column("processor", sa.String(40)))
        batch.add_column(sa.Column("input_sha256", sa.String(64)))
        batch.add_column(sa.Column("result", sa.JSON()))


def downgrade():
    with op.batch_alter_table("analyzer_receipts") as batch:
        for column in ("result", "input_sha256", "processor"):
            batch.drop_column(column)
    with op.batch_alter_table("live_resources") as batch:
        batch.drop_column("title")
        batch.drop_column("source_kind")
    with op.batch_alter_table("live_sources") as batch:
        batch.drop_column("fixture")
    with op.batch_alter_table("organization_rules") as batch:
        batch.drop_column("current_version")
    with op.batch_alter_table("policy_changes") as batch:
        batch.drop_column("carried_forward")
        batch.drop_column("relevance")
    with op.batch_alter_table("policy_versions") as batch:
        for column in ("authorized_at", "authorized_by", "claims_digest"):
            batch.drop_column(column)
    with op.batch_alter_table("services") as batch:
        batch.drop_column("approval_origin")
        batch.drop_column("kind")
    for table in ("workload_sessions", "task_events", "tasks", "workflows", "policy_claims", "rule_versions", "actors"):
        op.drop_table(table)
