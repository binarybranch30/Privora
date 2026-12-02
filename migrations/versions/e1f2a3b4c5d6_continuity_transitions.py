"""Keeping work moving and transition plans: tasks.fallback and deletion_requests.

Additive only. `tasks.fallback` is null for every existing task and stays null unless a workflow is configured to
send a redacted copy (workspace.redacted_fallback, proposed). `deletion_requests` holds drafts a person writes from
the receipts and sends themselves. Proposed, awaiting the product owner's approval (docs/ARCHITECTURE_DECISIONS.md).
"""
import sqlalchemy as sa
from alembic import op

revision = "e1f2a3b4c5d6"
down_revision = "d8e9f0a1b2c3"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("tasks", sa.Column("fallback", sa.String(length=16), nullable=True))
    op.create_table(
        "deletion_requests",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("service_id", sa.String(length=80), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", sa.String(length=80), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("recipient", sa.String(length=200), nullable=True),
        sa.Column("subject", sa.String(length=300), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("task_count", sa.Integer(), nullable=False),
        sa.Column("byte_count", sa.Integer(), nullable=False),
        sa.Column("first_sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("task_ids", sa.JSON(), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("follow_up_on", sa.Date(), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("note", sa.String(length=500), nullable=True),
    )
    op.create_index("ix_deletion_requests_service_id", "deletion_requests", ["service_id"])


def downgrade():
    op.drop_index("ix_deletion_requests_service_id", table_name="deletion_requests")
    op.drop_table("deletion_requests")
    op.drop_column("tasks", "fallback")
