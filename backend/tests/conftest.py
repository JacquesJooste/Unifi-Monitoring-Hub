import os
import tempfile

_db = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
os.environ.update(
    DATABASE_URL=os.environ.get("TEST_DATABASE_URL", f"sqlite:///{_db.name}"),
    HUB_SECRET_KEY="test-secret",
    WEBHOOK_TOKEN="tok",
    SCHEDULER_ENABLED="false",
    HUB_USERNAME="admin",
    HUB_PASSWORD="test-pass",
)

import pytest  # noqa: E402

from sqlalchemy import text  # noqa: E402

from app import auth, runtime  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.db import Base, SessionLocal, engine, init_db  # noqa: E402

_ORIGINAL = get_settings().model_dump()


@pytest.fixture(autouse=True)
def fresh_db():
    # Settings saved under Administration are written onto the shared Settings object; undo that.
    for key, value in _ORIGINAL.items():
        setattr(get_settings(), key, value)
    runtime.reset_cache()
    auth._FAILURES.clear()
    Base.metadata.drop_all(engine)
    with engine.begin() as conn:
        conn.execute(text("DROP TABLE IF EXISTS alembic_version"))
    init_db()
    yield


@pytest.fixture
def session():
    with SessionLocal() as s:
        yield s
