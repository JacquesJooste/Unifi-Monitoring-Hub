from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy import inspect, text

from app import db
from app.config import Settings, get_settings
from app.main import app
from app.models import SiteSnapshot
from app.retention import prune


def _settings(monkeypatch, **values):
    for k, v in values.items():
        monkeypatch.setattr(get_settings(), k, v)


def test_sign_in_protects_ui_and_api_but_not_webhooks(monkeypatch):
    _settings(monkeypatch, hub_password="s3cret", hub_username="admin")
    with TestClient(app) as c:
        assert c.get("/").status_code == 401
        assert c.get("/api/alarms").headers["www-authenticate"].startswith("Basic")
        assert c.get("/api/alarms", auth=("admin", "wrong")).status_code == 401
        assert c.get("/api/alarms", auth=("admin", "s3cret")).status_code == 200
        assert c.get("/api/health").json()["status"] == "ok"
        assert c.post("/api/webhooks/unifi/tok", json={"alarm": {"name": "x"}}).status_code == 202


def test_sign_in_off_without_password(monkeypatch):
    _settings(monkeypatch, hub_password="")
    with TestClient(app) as c:
        assert c.get("/api/alarms").status_code == 200


def test_unsafe_settings_are_reported():
    weak = Settings(hub_secret_key="", webhook_token="change-me", hub_password="")
    assert len(weak.problems()) == 3
    strong = Settings(hub_secret_key="k", webhook_token="x" * 32, hub_password="p")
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
        conn.execute(text("DROP TABLE alembic_version"))
        conn.execute(text("INSERT INTO connections (name, api_key_encrypted, base_url, created_at) "
                          "VALUES ('kept', 'x', 'https://api.ui.com', CURRENT_TIMESTAMP)"))
    db.run_migrations()
    with db.engine.connect() as conn:
        tables = set(inspect(conn).get_table_names())
        assert {"investigation_cases", "alarm_comments", "alembic_version"} <= tables
        assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar() == "0002"
        assert conn.execute(text("SELECT name FROM connections")).scalar() == "kept"
    db.run_migrations()  # idempotent


def test_migrations_match_models():
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    with db.engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), db.Base.metadata)
    assert diff == [], "models changed without a migration: run `alembic revision --autogenerate`"
