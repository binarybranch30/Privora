"""Integrations: webhook delivery log, automation tokens and their audit, vendor notices.

Additive only: four new tables, nothing existing changes. The features that write them are off by
default (LIVE_EVENT_HUB, LIVE_AUTOMATION_TOKENS, LIVE_NOTICES), so an instance with them off never
touches these tables. Proposed, awaiting the product owner's approval (docs/ARCHITECTURE_DECISIONS.md).
"""
import sqlalchemy as sa
from alembic import op

revision = "d8e9f0a1b2c3"
down_revision = "c4e5f6a7b8c9"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "integration_deliveries",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("event_id", sa.String(length=36), nullable=False),
        sa.Column("event", sa.String(length=40), nullable=False),
        sa.Column("target", sa.String(length=40), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("http_status", sa.Integer(), nullable=True),
        sa.Column("error", sa.String(length=200), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_integration_deliveries_at", "integration_deliveries", ["at"])
    op.create_index("ix_integration_deliveries_event_id", "integration_deliveries", ["event_id"])
    op.create_index("ix_integration_deliveries_target", "integration_deliveries", ["target"])

    op.create_table(
        "automation_tokens",
        sa.Column("id", sa.String(length=24), primary_key=True),
        sa.Column("name", sa.String(length=60), nullable=False),
        sa.Column("scopes", sa.JSON(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False, unique=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.create_table(
        "automation_token_uses",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("token_id", sa.String(length=24), nullable=False),
        sa.Column("token_name", sa.String(length=60), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("scope", sa.String(length=24), nullable=False),
        sa.Column("method", sa.String(length=8), nullable=False),
        sa.Column("path", sa.String(length=200), nullable=False),
        sa.Column("outcome", sa.String(length=16), nullable=False),
        sa.Column("detail", sa.String(length=200), nullable=True),
    )
    op.create_index("ix_automation_token_uses_token_id", "automation_token_uses", ["token_id"])
    op.create_index("ix_automation_token_uses_at", "automation_token_uses", ["at"])

    op.create_table(
        "vendor_notices",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("submitted_by", sa.String(length=80), nullable=True),
        sa.Column("message_id", sa.String(length=200), nullable=True, unique=True),
        sa.Column("sender", sa.String(length=320), nullable=False),
        sa.Column("sender_domain", sa.String(length=253), nullable=True),
        sa.Column("subject", sa.String(length=300), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("service_id", sa.String(length=80), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("effective_date", sa.Date(), nullable=True),
        sa.Column("effective_quote", sa.Text(), nullable=True),
        sa.Column("links", sa.JSON(), nullable=False),
        sa.Column("refresh", sa.JSON(), nullable=True),
        sa.Column("preview", sa.JSON(), nullable=True),
        sa.Column("candidates", sa.JSON(), nullable=True),
    )
    op.create_index("ix_vendor_notices_recorded_at", "vendor_notices", ["recorded_at"])
    op.create_index("ix_vendor_notices_service_id", "vendor_notices", ["service_id"])


def downgrade():
    op.drop_index("ix_vendor_notices_service_id", table_name="vendor_notices")
    op.drop_index("ix_vendor_notices_recorded_at", table_name="vendor_notices")
    op.drop_table("vendor_notices")
    op.drop_index("ix_automation_token_uses_at", table_name="automation_token_uses")
    op.drop_index("ix_automation_token_uses_token_id", table_name="automation_token_uses")
    op.drop_table("automation_token_uses")
    op.drop_table("automation_tokens")
    op.drop_index("ix_integration_deliveries_target", table_name="integration_deliveries")
    op.drop_index("ix_integration_deliveries_event_id", table_name="integration_deliveries")
    op.drop_index("ix_integration_deliveries_at", table_name="integration_deliveries")
    op.drop_table("integration_deliveries")
