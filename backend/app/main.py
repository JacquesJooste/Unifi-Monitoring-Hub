import logging
from datetime import datetime, timezone
from contextlib import asynccontextmanager
from pathlib import Path

from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from . import __version__, runtime
from .api.admin import router as admin_router
from .api.grafana import router as grafana_router
from .api.layer import router as layer_router
from .api.routes import router
from .auth import AuthMiddleware, seed_first_admin, seed_roles
from .config import get_settings
from .dashboards.templates import seed_templates
from .db import SessionLocal, init_db
from .llm.agent import seed_agents
from .monitoring import reconcile
from .retention import prune
from .unifi.sync import sync_all

logging.basicConfig(level=get_settings().log_level.upper(), format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("hub")


class _SkipHealthChecks(logging.Filter):
    """Keep container health checks (every 30 s) out of the access log."""

    def filter(self, record: logging.LogRecord) -> bool:
        return "/api/health" not in record.getMessage()


logging.getLogger("uvicorn.access").addFilter(_SkipHealthChecks())
ROOT = Path(__file__).resolve().parent


def bootstrap() -> None:
    """Migrate the database, apply settings saved in the hub and seed roles, agents and templates.

    UniFi accounts are never created from .env: the hub starts with none and they are added in Setup.
    """
    init_db()
    s = get_settings()
    with SessionLocal() as session:
        runtime.apply_saved(session)
        seed_roles(session)
        seed_first_admin(session)
        seed_agents(session, s.default_llm_provider)
        seed_templates(session)
    for problem in s.problems():
        log.warning("configuration: %s", problem)


def _reschedule(scheduler: BackgroundScheduler):
    def listener(changed: set[str]) -> None:
        if "poll_interval_seconds" in changed:
            seconds = get_settings().poll_interval_seconds
            scheduler.reschedule_job("unifi-sync", trigger="interval", seconds=seconds)
            log.info("poll interval changed to %s s", seconds)

    return listener


@asynccontextmanager
async def lifespan(app: FastAPI):
    bootstrap()
    scheduler = None
    s = get_settings()
    if s.scheduler_enabled:
        scheduler = BackgroundScheduler(timezone="UTC")
        scheduler.add_job(sync_all, "interval", seconds=s.poll_interval_seconds, args=[SessionLocal],
                          id="unifi-sync", max_instances=1, coalesce=True)
        # Expire "until it clears" mutes on time even when nobody has the Monitor open.
        scheduler.add_job(reconcile, "interval", minutes=1, args=[SessionLocal], id="mutes",
                          max_instances=1, coalesce=True)
        scheduler.add_job(prune, "interval", hours=6, args=[SessionLocal], id="retention",
                          max_instances=1, coalesce=True, next_run_time=datetime.now(timezone.utc))
        scheduler.start()
        runtime.listeners.append(_reschedule(scheduler))
    yield
    if scheduler:
        runtime.listeners.clear()
        scheduler.shutdown(wait=False)


app = FastAPI(title="UniFi Monitoring Hub", version=__version__, lifespan=lifespan)
app.add_middleware(AuthMiddleware)
app.include_router(router)
app.include_router(admin_router)
app.include_router(layer_router)
app.include_router(grafana_router)


def _web_dir() -> Path | None:
    """The built front end: /srv/web in the container, ../frontend/dist in a checkout."""
    configured = get_settings().web_dir
    for candidate in ([Path(configured)] if configured else []) + [ROOT.parent / "web", ROOT.parent.parent / "frontend" / "dist"]:
        if (candidate / "index.html").is_file():
            return candidate
    return None


WEB = _web_dir()
NOT_BUILT = """<!doctype html><title>UniFi Monitoring Hub</title><body style="font-family:system-ui;padding:2rem">
<h1>UniFi Monitoring Hub</h1><p>The API is running, but the web interface has not been built.
Run <code>npm ci &amp;&amp; npm run build</code> in <code>frontend/</code>, or use <code>docker compose up -d --build</code>.</p>
<p><a href="/docs">API documentation</a></p></body>"""

if WEB and (WEB / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=WEB / "assets"), name="assets")


@app.get("/{path:path}", include_in_schema=False)
def spa(path: str):
    """Serve the single-page app: real files where they exist, otherwise index.html for client-side routes."""
    if path.startswith("api/"):
        raise HTTPException(404)
    if WEB is None:
        return HTMLResponse(NOT_BUILT)
    target = (WEB / path).resolve()
    if path and target.is_file() and target.is_relative_to(WEB.resolve()):
        return FileResponse(target)
    return FileResponse(WEB / "index.html", headers={"Cache-Control": "no-cache"})
