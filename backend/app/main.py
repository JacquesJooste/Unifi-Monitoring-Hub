import logging
from datetime import datetime, timezone
from contextlib import asynccontextmanager
from pathlib import Path

from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select

from . import __version__
from .api.routes import router
from .auth import BasicAuthMiddleware
from .config import get_settings
from .db import SessionLocal, init_db
from .llm.agent import seed_agents
from .models import Connection
from .retention import prune
from .security import encrypt
from .unifi.sync import discover_connection, sync_all

logging.basicConfig(level=get_settings().log_level.upper(), format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("hub")


class _SkipHealthChecks(logging.Filter):
    """Keep container health checks (every 30 s) out of the access log."""

    def filter(self, record: logging.LogRecord) -> bool:
        return "/api/health" not in record.getMessage()


logging.getLogger("uvicorn.access").addFilter(_SkipHealthChecks())
STATIC = Path(__file__).parent / "static"


def bootstrap() -> None:
    """Migrate the database, seed the default agent and, if UNIFI_API_KEY is set, a first connection."""
    s = get_settings()
    for problem in s.problems():
        log.warning("configuration: %s", problem)
    init_db()
    with SessionLocal() as session:
        seed_agents(session, s.default_llm_provider)
        if s.unifi_api_key and not session.scalars(select(Connection)).first():
            conn = Connection(name="Default (from env)", api_key_encrypted=encrypt(s.unifi_api_key), base_url=s.unifi_api_base)
            session.add(conn)
            session.commit()
            try:
                log.info("discovered %s", discover_connection(session, conn))
            except Exception as exc:
                log.warning("initial discovery failed: %s", exc)


@asynccontextmanager
async def lifespan(app: FastAPI):
    bootstrap()
    scheduler = None
    s = get_settings()
    if s.scheduler_enabled:
        scheduler = BackgroundScheduler(timezone="UTC")
        scheduler.add_job(sync_all, "interval", seconds=s.poll_interval_seconds, args=[SessionLocal],
                          id="unifi-sync", max_instances=1, coalesce=True)
        scheduler.add_job(prune, "interval", hours=6, args=[SessionLocal], id="retention",
                          max_instances=1, coalesce=True, next_run_time=datetime.now(timezone.utc))
        scheduler.start()
    yield
    if scheduler:
        scheduler.shutdown(wait=False)


app = FastAPI(title="UniFi Monitoring Hub", version=__version__, lifespan=lifespan)
app.add_middleware(BasicAuthMiddleware)
app.include_router(router)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC / "index.html")
