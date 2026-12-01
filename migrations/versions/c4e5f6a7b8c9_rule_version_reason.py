"""Record why and by whom each rule version was created.

Rule versions can now be created from the dashboard. Each keeps the written reason and where it
came from ("config" for the registry file, "dashboard" for an administrator's edit). Additive and
nullable: existing versions keep working unchanged.
"""
import sqlalchemy as sa
from alembic import op

revision = "c4e5f6a7b8c9"
down_revision = "b7a1c2d3e4f5"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("rule_versions") as batch:
        batch.add_column(sa.Column("reason", sa.Text(), nullable=True))
        batch.add_column(sa.Column("created_by", sa.String(length=40), nullable=True))


def downgrade():
    with op.batch_alter_table("rule_versions") as batch:
        batch.drop_column("created_by")
        batch.drop_column("reason")
