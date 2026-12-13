from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import String, inspect, text

from app import db
from app.config import Settings, get_settings
from app.main import app
from app.models import SiteSnapshot
from app.retention import prune

from .fixtures import hub_client


def _settings(monkeypatch, **values):
    for k, v in values.items():
        monkeypatch.setattr(get_settings(), k, v)


def test_unsafe_settings_are_reported():
    weak = Settings(hub_secret_key="", webhook_token="change-me")
    assert len(weak.problems()) == 2
    strong = Settings(hub_secret_key="k", webhook_token="x" * 32)
    assert strong.problems() == []


def test_retention_prunes_old_snapshots(session):
    now = datetime.now(timezone.utc)
    session.add_all([SiteSnapshot(site_id="s", ts=now - timedelta(days=400)), SiteSnapshot(site_id="s", ts=now)])
    session.commit()
    assert prune(db.SessionLocal, days=365) == {"site_snapshots": 1, "isp_metrics": 0}
    assert prune(db.SessionLocal, days=0) == {}
    assert session.query(SiteSnapshot).count() == 1


def test_database_created_before_migrations_is_stamped_and_upgraded():
    # Simulate a proof-of-concept database: baseline tables, no case tables, no migration history.
    with db.engine.begin() as conn:
        conn.execute(text("DROP TABLE alarm_comments"))
        conn.execute(text("DROP TABLE investigation_cases"))
        conn.execute(text("DROP TABLE dashboards"))
        conn.execute(text("DROP TABLE alembic_version"))
        conn.execute(text("INSERT INTO connections (name, api_key_encrypted, base_url, created_at) "
                          "VALUES ('kept', 'x', 'https://api.ui.com', CURRENT_TIMESTAMP)"))
    db.run_migrations()
    with db.engine.connect() as conn:
        tables = set(inspect(conn).get_table_names())
        assert {"investigation_cases", "alarm_comments", "alembic_version"} <= tables
        assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar() == _head()
        assert conn.execute(text("SELECT name FROM connections")).scalar() == "kept"
    db.run_migrations()  # idempotent


def test_migrations_match_models():
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    with db.engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), db.Base.metadata)
    assert diff == [], "models changed without a migration: run `alembic revision --autogenerate`"


def test_existing_author_fields_are_widened_by_migration():
    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    with db.engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)) as operations:
            for table, column in (("alarm_comments", "author"), ("investigation_cases", "created_by")):
                with operations.batch_alter_table(table) as batch:
                    batch.alter_column(
                        column,
                        existing_type=db.Base.metadata.tables[table].c[column].type,
                        type_=String(100),
                        existing_nullable=True,
                    )
        conn.execute(text("UPDATE alembic_version SET version_num = '0004'"))

    db.run_migrations()
    with db.engine.connect() as conn:
        for table, column in (("alarm_comments", "author"), ("investigation_cases", "created_by")):
            actual = next(c for c in inspect(conn).get_columns(table) if c["name"] == column)
            assert actual["type"].length == 200


def test_grafana_init_grants_exclude_authentication_tables():
    from pathlib import Path

    script = Path(__file__).resolve().parents[2] / "db" / "init" / "01-grafana-readonly.sh"
    contents = script.read_text()
    excluded = ("roles", "users", "user_sessions", "app_settings")
    assert all(f"'{table}'" in contents for table in excluded)
    assert "GRANT SELECT ON ALL TABLES IN SCHEMA public" not in contents


def test_migration_revokes_grafana_auth_table_grants():
    import importlib.util
    from pathlib import Path
    from types import SimpleNamespace

    migration_path = Path(__file__).resolve().parents[1] / "migrations" / "versions" / (
        "0005_grafana_auth_privileges_and_author_lengths.py"
    )
    spec = importlib.util.spec_from_file_location("migration_0005", migration_path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    class Bind:
        dialect = SimpleNamespace(name="postgresql")

        def __init__(self):
            self.statements = []

        def execute(self, statement):
            self.statements.append(str(statement))
            return SimpleNamespace(scalar=lambda: True)

    bind = Bind()
    migration._revoke_grafana_auth_table_grants(bind, set(migration.AUTH_TABLES))
    revoke = next(statement for statement in bind.statements if statement.startswith("REVOKE"))
    assert all(f'public."{table}"' in revoke for table in migration.AUTH_TABLES)
    assert "FROM grafana_ro" in revoke


def _head() -> str:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    return ScriptDirectory.from_config(Config(str(db.MIGRATIONS))).get_current_head()


def test_web_app_routes_fall_back_to_index(tmp_path, monkeypatch):
    import app.main as main

    (tmp_path / "index.html").write_text("<div id=root></div>")
    (tmp_path / "favicon.svg").write_text("<svg/>")
    monkeypatch.setattr(main, "WEB", tmp_path)
    with hub_client() as c:
        assert c.get("/dashboards/3").text == "<div id=root></div>"
        assert c.get("/favicon.svg").text == "<svg/>"
        assert c.get("/../../etc/passwd").text == "<div id=root></div>"
        assert c.get("/api/nope").status_code == 404
    monkeypatch.setattr(main, "WEB", None)
    with TestClient(app) as c:
        assert "has not been built" in c.get("/").text
