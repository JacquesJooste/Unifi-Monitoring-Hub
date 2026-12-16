"""The hub's own layer over UniFi data: overlays, site comments, mutes, alarm rules, Grafana pins;
gateway model on hosts.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-16
"""
import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    existing = set(inspector.get_table_names())

    if "model" not in {c["name"] for c in inspector.get_columns("hosts")}:
        with op.batch_alter_table("hosts") as batch:
            batch.add_column(sa.Column("model", sa.String(length=100), nullable=True))

    if "overlays" not in existing:
        op.create_table(
            "overlays",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("object_type", sa.String(length=20), nullable=False),
            sa.Column("object_key", sa.String(length=420), nullable=False),
            sa.Column("name", sa.String(length=200), nullable=True),
            sa.Column("description", sa.Text(), nullable=True),
            sa.Column("flagged", sa.Boolean(), nullable=False),
            sa.Column("flag_level", sa.String(length=20), nullable=False),
            sa.Column("flag_note", sa.Text(), nullable=True),
            sa.Column("flagged_by", sa.String(length=200), nullable=True),
            sa.Column("flagged_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("updated_by", sa.String(length=200), nullable=True),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("object_type", "object_key", name="uq_overlay_object"),
        )
    if "site_comments" not in existing:
        op.create_table(
            "site_comments",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("site_id", sa.String(length=420), nullable=False),
            sa.Column("text", sa.Text(), nullable=False),
            sa.Column("author", sa.String(length=200), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index("ix_site_comments_site_id", "site_comments", ["site_id"])
    if "mutes" not in existing:
        op.create_table(
            "mutes",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("fingerprint", sa.String(length=600), nullable=False),
            sa.Column("mode", sa.String(length=20), nullable=False),
            sa.Column("until", sa.DateTime(timezone=True), nullable=True),
            sa.Column("reason", sa.Text(), nullable=True),
            sa.Column("title", sa.String(length=300), nullable=True),
            sa.Column("site_id", sa.String(length=420), nullable=True),
            sa.Column("created_by", sa.String(length=200), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("last_active_at", sa.DateTime(timezone=True), nullable=True),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("fingerprint"),
        )
        op.create_index("ix_mutes_site_id", "mutes", ["site_id"])
    if "alarm_rules" not in existing:
        op.create_table(
            "alarm_rules",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("match_key", sa.String(length=300), nullable=False),
            sa.Column("display_name", sa.String(length=300), nullable=True),
            sa.Column("severity", sa.String(length=30), nullable=True),
            sa.Column("description", sa.Text(), nullable=True),
            sa.Column("visible_fields", sa.JSON(), nullable=False),
            sa.Column("site_param", sa.String(length=200), nullable=True),
            sa.Column("device_param", sa.String(length=200), nullable=True),
            sa.Column("updated_by", sa.String(length=200), nullable=True),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("match_key"),
        )
    if "grafana_links" not in existing:
        op.create_table(
            "grafana_links",
            sa.Column("id", sa.Integer(), nullable=False),
            sa.Column("uid", sa.String(length=100), nullable=False),
            sa.Column("title", sa.String(length=300), nullable=False),
            sa.Column("added_by", sa.String(length=200), nullable=True),
            sa.Column("added_at", sa.DateTime(timezone=True), nullable=False),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("uid"),
        )


def downgrade() -> None:
    for table in ("grafana_links", "alarm_rules", "mutes", "site_comments", "overlays"):
        op.drop_table(table)
    with op.batch_alter_table("hosts") as batch:
        batch.drop_column("model")
