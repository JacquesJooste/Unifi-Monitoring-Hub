"""Investigation cases and alarm comments

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-12
"""
import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # A database that ran the case builder branch before migrations existed already has these tables.
    existing = set(sa.inspect(op.get_bind()).get_table_names())
    if "investigation_cases" not in existing:
        op.create_table(
            "investigation_cases",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("title", sa.String(length=200), nullable=False),
            sa.Column("labels", sa.Text(), nullable=False),
            sa.Column("blocks", sa.JSON(), nullable=False),
            sa.Column("revision", sa.Integer(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id"),
        )
    if "alarm_comments" not in existing:
        op.create_table(
            "alarm_comments",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("alarm_id", sa.Integer(), nullable=False),
            sa.Column("text", sa.Text(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["alarm_id"], ["alarm_events.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_alarm_comments_alarm_id", "alarm_comments", ["alarm_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_alarm_comments_alarm_id", table_name="alarm_comments")
    op.drop_table("alarm_comments")
    op.drop_table("investigation_cases")
