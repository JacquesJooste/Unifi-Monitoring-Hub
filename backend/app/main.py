import logging
from contextlib import asynccontextmanager
from pathlib import Path

from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select

from .api.routes import router
from .config import get_settings
from .db import SessionLocal, init_db
from .llm.agent import seed_agents
from .models import Connection
from .security import encrypt
from .unifi.sync import discover_connection, sync_all

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("hub")
STATIC = Path(__file__).parent / "static"


def bootstrap() -> None:
    """Create tables, seed the default agent and, if UNIFI_API_KEY is set, a first connection."""
    s = get_settings()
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
        scheduler.start()
    yield
    if scheduler:
        scheduler.shutdown(wait=False)


app = FastAPI(title="UniFi Monitoring Hub", version="0.1.0", lifespan=lifespan)
app.include_router(router)
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC / "index.html")
