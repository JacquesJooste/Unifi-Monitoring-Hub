"""Restrict Grafana access to authentication tables and widen author fields.

Revision ID: 0005
Revises: 0004
"""
import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

AUTH_TABLES = ("roles", "users", "user_sessions", "app_settings")
AUTHOR_COLUMNS = {
    "alarm_comments": "author",
    "investigation_cases": "created_by",
}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_tables = set(inspector.get_table_names())

    for table_name, column_name in AUTHOR_COLUMNS.items():
        if table_name not in existing_tables:
            continue
        columns = {column["name"]: column for column in inspector.get_columns(table_name)}
        column = columns.get(column_name)
        if column is not None and getattr(column["type"], "length", None) != 200:
            with op.batch_alter_table(table_name) as batch:
                batch.alter_column(
                    column_name,
                    existing_type=column["type"],
                    type_=sa.String(length=200),
                    existing_nullable=column["nullable"],
                )

    _revoke_grafana_auth_table_grants(bind, existing_tables)


def _revoke_grafana_auth_table_grants(bind, existing_tables: set[str]) -> None:
    if bind.dialect.name != "postgresql":
        return
    if not bind.execute(sa.text("SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'grafana_ro')")).scalar():
        return

    # Default privileges grant access as tables are created; the table owner must
    # revoke that grant here. A permission error aborts the migration rather than
    # leaving authentication data readable by Grafana.
    tables = [name for name in AUTH_TABLES if name in existing_tables]
    if tables:
        table_list = ", ".join(f'public."{name}"' for name in tables)
        bind.execute(sa.text(f"REVOKE SELECT ON TABLE {table_list} FROM grafana_ro"))


def downgrade() -> None:
    # Keep Grafana's authentication-table access revoked when rolling back schema changes.
    for table_name, column_name in AUTHOR_COLUMNS.items():
        inspector = sa.inspect(op.get_bind())
        if table_name not in inspector.get_table_names():
            continue
        columns = {column["name"]: column for column in inspector.get_columns(table_name)}
        column = columns.get(column_name)
        if column is not None and getattr(column["type"], "length", None) != 100:
            with op.batch_alter_table(table_name) as batch:
                batch.alter_column(
                    column_name,
                    existing_type=column["type"],
                    type_=sa.String(length=100),
                    existing_nullable=column["nullable"],
                )
