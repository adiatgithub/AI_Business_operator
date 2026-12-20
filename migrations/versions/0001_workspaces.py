"""Create the Relay workspace schema without modifying login credentials."""
from alembic import op
import sqlalchemy as sa

revision = "0001"
down_revision = None


def upgrade():
    spaces = op.create_table("workspaces",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("owner", sa.Text, nullable=False),
        sa.Column("name", sa.Text, nullable=False),
        sa.UniqueConstraint("owner", "name"))
    op.bulk_insert(spaces, [{"owner": "operator", "name": "My business"}])
    op.create_table("leads",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("workspace_id", sa.Integer, sa.ForeignKey("workspaces.id"), nullable=False),
        sa.Column("name", sa.Text), sa.Column("email", sa.Text, nullable=False),
        sa.Column("message", sa.Text), sa.Column("budget", sa.BigInteger),
        sa.Column("days", sa.Integer), sa.Column("consent", sa.Integer),
        sa.Column("intent", sa.Text), sa.Column("stage", sa.Text),
        sa.Column("token", sa.Text, unique=True, nullable=False),
        sa.Column("created", sa.BigInteger), sa.Column("slot", sa.Text),
        sa.UniqueConstraint("workspace_id", "email"), sa.UniqueConstraint("workspace_id", "slot"))
    op.create_table("mail",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("lead", sa.Integer, sa.ForeignKey("leads.id"), nullable=False),
        sa.Column("kind", sa.Text), sa.Column("due", sa.BigInteger),
        sa.Column("status", sa.Text, server_default="pending"),
        sa.Column("attempts", sa.Integer, server_default="0"),
        sa.Column("body", sa.Text), sa.Column("channel", sa.Text),
        sa.UniqueConstraint("lead", "kind"))


def downgrade():
    raise RuntimeError("Keep the PostgreSQL records intact. Switch to the original SQLite file for rollback.")
