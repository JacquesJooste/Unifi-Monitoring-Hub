import os
import tempfile

_db = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
os.environ.update(
    DATABASE_URL=os.environ.get("TEST_DATABASE_URL", f"sqlite:///{_db.name}"),
    HUB_SECRET_KEY="test-secret",
    WEBHOOK_TOKEN="tok",
    SCHEDULER_ENABLED="false",
    UNIFI_API_KEY="",
)

import pytest  # noqa: E402

from sqlalchemy import text  # noqa: E402

from app.db import Base, SessionLocal, engine, init_db  # noqa: E402


@pytest.fixture(autouse=True)
def fresh_db():
    Base.metadata.drop_all(engine)
    with engine.begin() as conn:
        conn.execute(text("DROP TABLE IF EXISTS alembic_version"))
    init_db()
    yield


@pytest.fixture
def session():
    with SessionLocal() as s:
        yield s
