import logging
import time
from collections.abc import Iterator
from pathlib import Path

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import Settings, get_settings

log = logging.getLogger(__name__)


class Base(DeclarativeBase):
    pass


def database_url(s: Settings) -> URL:
    if s.database_url:
        return make_url(s.database_url)
    if s.postgres_host:
        # URL.create escapes the password, so any characters are safe.
        return URL.create(
            "postgresql+psycopg",
            username=s.postgres_user,
            password=s.postgres_password or None,
            host=s.postgres_host,
            port=s.postgres_port,
            database=s.postgres_db,
        )
    return make_url("sqlite:///./hub.db")


def _make_engine(url: URL):
    kwargs = {"pool_pre_ping": True}
    if url.get_backend_name() == "sqlite":
        kwargs["connect_args"] = {"check_same_thread": False}
    elif url.get_backend_name() == "postgresql":
        kwargs["connect_args"] = {"connect_timeout": 2}
    return create_engine(url, **kwargs)


engine = _make_engine(database_url(get_settings()))
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def wait_for_db(attempts: int | None = None, delay: float = 2.0) -> None:
    """Retry until the database accepts connections, with a clear message if it never does."""
    attempts = attempts or get_settings().db_connect_attempts
    deadline = time.monotonic() + 60
    for i in range(1, attempts + 1):
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            return
        except OperationalError as exc:
            reason = (str(exc.orig).strip().splitlines() or [""])[0] if exc.orig else str(exc)
            if "password authentication failed" in reason:
                raise RuntimeError(
                    "The database rejected the password. If POSTGRES_PASSWORD changed after the first "
                    "start, the database volume still has the old one: restore the old value, or reset "
                    "the volume with `docker compose down -v` (this deletes stored hub data)."
                ) from exc
            if i < attempts and time.monotonic() + delay < deadline:
                log.warning("database not ready (attempt %s/%s): %s", i, attempts, reason)
                time.sleep(delay)
                if time.monotonic() < deadline:
                    continue
            raise RuntimeError(f"Database not reachable after {i} attempts: {reason}") from exc


MIGRATIONS = Path(__file__).resolve().parent.parent / "alembic.ini"
# Revision matching the schema that the proof of concept created with create_all().
BASELINE_REVISION = "0001"


def run_migrations() -> None:
    """Bring the schema up to date with Alembic.

    Databases created before migrations existed have tables but no ``alembic_version``:
    they are stamped at the baseline first, so their data is kept and only newer
    migrations run.
    """
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(MIGRATIONS))
    cfg.set_main_option("script_location", str(MIGRATIONS.parent / "migrations"))
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        tables = set(inspect(conn).get_table_names())
        if "alembic_version" not in tables and "alarm_events" in tables:
            log.info("existing database without migration history: stamping baseline %s", BASELINE_REVISION)
            command.stamp(cfg, BASELINE_REVISION)
        command.upgrade(cfg, "head")


def init_db() -> None:
    from . import models  # noqa: F401  (registers tables)

    wait_for_db()
    run_migrations()


def get_session() -> Iterator[Session]:
    with SessionLocal() as session:
        yield session
