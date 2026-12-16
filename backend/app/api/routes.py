from __future__ import annotations

import asyncio
import json
import secrets
from uuid import uuid4
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from .. import __version__
from ..auth import CurrentUser, current_user, require
from ..config import get_settings
from ..db import SessionLocal, get_session
from ..llm.agent import run_agent
from ..llm.providers import PROVIDERS, provider_status
from ..llm.tools import TOOL_NAMES
from ..dashboards.query import WidgetQuery, catalogue, run_widget
from ..models import (Agent, AgentRun, AlarmComment, AlarmEvent, Connection, Dashboard, Device, Host, InvestigationCase, Site,
                      SiteSnapshot, utcnow)
from ..hublayer import alarm_view, comment_counts, load_layer, param_names, site_view
from ..monitoring import priority
from ..security import encrypt
from ..unifi.client import UnifiApiError, UnifiClient
from ..unifi.sync import discover_connection, parse_ts, sync_connection
from ..webhooks import map_payload, resolve_location

router = APIRouter(prefix="/api")


def _dump(obj, fields: list[str]) -> dict:
    return {f: getattr(obj, f) for f in fields}


# -- meta ----------------------------------------------------------------------
@router.get("/health")
def health(session: Session = Depends(get_session)):
    """Liveness and database check, used by the container health check. Open without sign-in."""
    try:
        session.execute(text("SELECT 1"))
    except Exception:
        raise HTTPException(503, "database unavailable")
    return {"status": "ok", "version": __version__}


@router.get("/config")
def config(user: CurrentUser = Depends(current_user)):
    s = get_settings()
    return {
        "grafana_url": s.grafana_public_url if user.can("grafana") else "",
        "webhook_path": "/api/webhooks/unifi/<WEBHOOK_TOKEN>",
        "poll_interval_seconds": s.poll_interval_seconds,
        "version": __version__,
        "warnings": s.problems(),
        "providers": provider_status(),
        "tools": TOOL_NAMES,
    }


# -- webhooks ------------------------------------------------------------------
@router.post("/webhooks/unifi/{token}", status_code=202)
async def receive_unifi_webhook(
    token: str, request: Request, site: str | None = None, host: str | None = None, session: Session = Depends(get_session)
):
    if not secrets.compare_digest(token, get_settings().webhook_token):
        raise HTTPException(status_code=404)
    try:
        payload = await request.json()
    except ValueError:
        body = (await request.body()).decode(errors="replace")
        payload = {"message": body}
    if not isinstance(payload, dict):
        payload = {"items": payload}

    event = map_payload(payload, site_hint=site, host_hint=host)
    # Locate it: site hint, device inventory, the console named in the payload, alarm rules.
    rule = load_layer(session, with_sites=False).rule_for(event.alarm_name, event.event_key)
    resolve_location(session, event, rule)
    session.add(event)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        existing = session.scalars(select(AlarmEvent).where(AlarmEvent.payload_hash == event.payload_hash)).first()
        return {"id": existing.id if existing else None, "duplicate": True}
    return {"id": event.id, "duplicate": False, "alarm": event.alarm_name, "severity": event.severity}


ALARM_FIELDS = ["id", "received_at", "event_time", "source", "alarm_name", "event_key", "severity",
                "device_mac", "device_name", "site_id", "host_id", "message", "link"]


@router.get("/alarms")
def list_alarms(
    site_id: str | None = None,
    severity: str | None = None,
    since: str | None = None,
    after_id: int | None = None,
    limit: int = 100,
    session: Session = Depends(get_session),
):
    q = select(AlarmEvent)
    if site_id:
        q = q.where(AlarmEvent.site_id == site_id)
    if severity:
        q = q.where(AlarmEvent.severity == severity)
    if since and (ts := parse_ts(since)):
        q = q.where(AlarmEvent.received_at >= ts)
    if after_id:
        q = q.where(AlarmEvent.id > after_id)
    rows = session.scalars(q.order_by(AlarmEvent.id.desc()).limit(min(limit, 1000))).all()
    return present_alarms(session, rows)


def present_alarms(session: Session, rows: list[AlarmEvent]) -> list[dict]:
    """Alarms as the hub shows them: source columns plus the hub layer (rules, overlays, mutes)."""
    if not rows:
        return []
    layer = load_layer(session)
    _, comments = comment_counts(session)
    return [{**_dump(r, ALARM_FIELDS), **alarm_view(r, layer), "comment_count": comments.get(r.id, 0)} for r in rows]


@router.get("/alarms/{alarm_id}")
def get_alarm(alarm_id: int, session: Session = Depends(get_session)):
    row = session.get(AlarmEvent, alarm_id)
    if not row:
        raise HTTPException(404)
    return {**present_alarms(session, [row])[0], "raw": row.raw, "params": param_names(row.raw)}


class CommentIn(BaseModel):
    text: str = Field(min_length=1, max_length=10000)


@router.get("/alarms/{alarm_id}/comments")
def list_alarm_comments(alarm_id: int, session: Session = Depends(get_session)):
    session.get(AlarmEvent, alarm_id) or _404()
    comments = session.scalars(select(AlarmComment).where(AlarmComment.alarm_id == alarm_id).order_by(AlarmComment.id)).all()
    return [_dump(c, ["id", "text", "author", "created_at"]) for c in comments]


@router.post("/alarms/{alarm_id}/comments", status_code=201)
def add_alarm_comment(alarm_id: int, body: CommentIn, user: CurrentUser = Depends(current_user),
                      session: Session = Depends(get_session)):
    session.get(AlarmEvent, alarm_id) or _404()
    if not body.text.strip():
        raise HTTPException(422, "Comment cannot be blank")
    comment = AlarmComment(alarm_id=alarm_id, text=body.text.strip(), author=user.display_name or user.username)
    session.add(comment)
    session.commit()
    return _dump(comment, ["id", "text", "author", "created_at"])


@router.get("/alarms-stream")
async def alarm_stream(request: Request, after_id: int = 0):
    """Server-sent events: pushes new alarms as they arrive (live view)."""

    async def gen():
        last = after_id
        while not await request.is_disconnected():
            with SessionLocal() as s:
                rows = s.scalars(select(AlarmEvent).where(AlarmEvent.id > last).order_by(AlarmEvent.id).limit(100)).all()
                for item in present_alarms(s, list(rows)):
                    last = item["id"]
                    yield f"data: {json.dumps(item, default=str)}\n\n"
            yield ": keep-alive\n\n"
            await asyncio.sleep(2)

    return StreamingResponse(gen(), media_type="text/event-stream")


# -- investigation cases -------------------------------------------------------
class CaseBlock(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()), min_length=1, max_length=100)
    kind: str = Field(pattern="^(evidence|text|image)$")
    # Where evidence came from, so the report can lay it out to suit: an alarm, a site snapshot,
    # an AI summary or an AI conversation. Empty for notes, images and older evidence.
    source: str = Field(default="", pattern="^(|alarm|site|ai_summary|ai_conversation)$")
    title: str = Field(default="", max_length=300)
    group: str = Field(default="", max_length=300)
    content: str = Field(default="", max_length=3000000)
    # The analyst's commentary on a piece of evidence, printed with it.
    note: str = Field(default="", max_length=20000)
    added_by: str = Field(default="", max_length=200)
    added_at: str = Field(default="", max_length=40)


class CaseIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    labels: str = Field(default="", max_length=1000)
    summary: str = Field(default="", max_length=20000)
    blocks: list[CaseBlock] = Field(default_factory=list, max_length=200)


class CaseUpdate(CaseIn):
    revision: int = Field(ge=1)


CASE_FIELDS = ["id", "title", "labels", "summary", "blocks", "revision", "created_by", "created_at", "updated_at"]


def _is_sqlite_lock_error(exc: OperationalError) -> bool:
    original = exc.orig
    code = getattr(original, "sqlite_errorcode", None)
    if code is not None and (code & 0xFF) in (5, 6):  # SQLITE_BUSY / SQLITE_LOCKED
        return True
    message = str(original).lower()
    return any(text in message for text in ("database is locked", "database table is locked", "database schema is locked"))


@router.get("/cases")
def list_cases(session: Session = Depends(get_session)):
    rows = session.execute(
        select(InvestigationCase.id, InvestigationCase.title, InvestigationCase.revision, InvestigationCase.updated_at)
        .order_by(InvestigationCase.updated_at.desc())
    ).mappings().all()
    return [dict(row) for row in rows]


@router.post("/cases", status_code=201)
def create_case(body: CaseIn, user: CurrentUser = Depends(current_user), session: Session = Depends(get_session)):
    if not body.title.strip():
        raise HTTPException(422, "Title cannot be blank")
    case = InvestigationCase(**body.model_dump(), created_by=user.display_name or user.username)
    session.add(case)
    session.commit()
    return _dump(case, CASE_FIELDS)


@router.get("/cases/{case_id}")
def get_case(case_id: int, session: Session = Depends(get_session)):
    case = _ensure_case_block_ids(case_id, session) or _404()
    return _dump(case, CASE_FIELDS)


def _ensure_case_block_ids(case_id: int, session: Session) -> InvestigationCase | None:
    """Persist identifiers for blocks created before block IDs were introduced."""
    for _ in range(5):
        try:
            row = session.execute(
                select(InvestigationCase.revision, InvestigationCase.blocks)
                .where(InvestigationCase.id == case_id)
            ).one_or_none()
            if row is None:
                return None
            blocks = row.blocks or []
            normalized = []
            changed = False
            for block in blocks:
                item = dict(block)
                if not item.get("id"):
                    item["id"] = str(uuid4())
                    changed = True
                normalized.append(item)
            if not changed:
                return session.get(InvestigationCase, case_id)
            result = session.execute(
                update(InvestigationCase)
                .where(InvestigationCase.id == case_id, InvestigationCase.revision == row.revision)
                .values(blocks=normalized, revision=InvestigationCase.revision + 1, updated_at=utcnow())
            )
            if result.rowcount:
                session.commit()
                return session.get(InvestigationCase, case_id)
            session.rollback()
        except OperationalError as exc:
            session.rollback()
            if not _is_sqlite_lock_error(exc):
                raise
    raise HTTPException(409, "Case changed elsewhere; reload it before saving")


@router.put("/cases/{case_id}")
def update_case(case_id: int, body: CaseUpdate, session: Session = Depends(get_session)):
    if not body.title.strip():
        raise HTTPException(422, "Title cannot be blank")
    values = body.model_dump(exclude={"revision"})
    result = session.execute(
        update(InvestigationCase)
        .where(InvestigationCase.id == case_id, InvestigationCase.revision == body.revision)
        .values(**values, revision=InvestigationCase.revision + 1, updated_at=utcnow())
    )
    if not result.rowcount:
        if not session.get(InvestigationCase, case_id):
            raise HTTPException(404)
        raise HTTPException(409, "Case changed elsewhere; reload it before saving")
    session.commit()
    return _dump(session.get(InvestigationCase, case_id), CASE_FIELDS)


class EvidenceIn(BaseModel):
    source: str = Field(pattern="^(alarm|site|ai_summary|ai_conversation)$")
    title: str = Field(default="", max_length=300)
    group: str = Field(default="", max_length=300)
    data: dict


@router.post("/cases/{case_id}/evidence", status_code=201)
def add_case_evidence(case_id: int, body: EvidenceIn, user: CurrentUser = Depends(current_user),
                      session: Session = Depends(get_session)):
    """Append one piece of evidence on the server, so "Add to case" never races an edit in progress."""
    content = json.dumps(body.data, default=str)
    if len(content) > 3000000:
        raise HTTPException(422, "That evidence is too large")
    block = CaseBlock(kind="evidence", source=body.source, title=body.title, group=body.group, content=content,
                      added_by=user.display_name or user.username, added_at=utcnow().isoformat(timespec="seconds"))
    for _ in range(5):
        case = _ensure_case_block_ids(case_id, session) or _404()
        blocks = case.blocks or []
        if len(blocks) >= 200:
            raise HTTPException(422, "This case is full (200 items)")
        appended = [*blocks, block.model_dump()]
        revision = case.revision
        try:
            result = session.execute(
                update(InvestigationCase)
                .where(InvestigationCase.id == case_id, InvestigationCase.revision == revision)
                .values(blocks=appended, revision=InvestigationCase.revision + 1, updated_at=utcnow())
            )
            if result.rowcount:
                session.commit()
                return {"id": case.id, "title": case.title, "revision": revision + 1, "blocks": len(appended)}
        except OperationalError as exc:
            session.rollback()
            if not _is_sqlite_lock_error(exc):
                raise
            continue
        session.rollback()
    raise HTTPException(409, "Case changed repeatedly; retry adding evidence")


@router.delete("/cases/{case_id}", status_code=204)
def delete_case(case_id: int, session: Session = Depends(get_session)):
    case = session.get(InvestigationCase, case_id) or _404()
    session.delete(case)
    session.commit()


# -- connections and discovery ---------------------------------------------------
class DiscoverIn(BaseModel):
    api_key: str
    base_url: str | None = None


class ConnectionIn(DiscoverIn):
    name: str = "UniFi account"


CONN_FIELDS = ["id", "name", "base_url", "created_at", "last_sync_at", "last_error"]


@router.post("/discover", dependencies=[Depends(require("configure"))])
def discover_preview(body: DiscoverIn):
    """Discover consoles and sites for an API key without saving anything."""
    try:
        with UnifiClient(body.api_key, body.base_url or get_settings().unifi_api_base) as c:
            return c.discover()
    except UnifiApiError as exc:
        raise HTTPException(status_code=502 if exc.status >= 500 else 400, detail=str(exc))


@router.get("/connections", dependencies=[Depends(require("configure"))])
def list_connections(session: Session = Depends(get_session)):
    return [_dump(c, CONN_FIELDS) for c in session.scalars(select(Connection)).all()]


@router.post("/connections", status_code=201, dependencies=[Depends(require("configure"))])
def create_connection(body: ConnectionIn, session: Session = Depends(get_session)):
    conn = Connection(
        name=body.name, api_key_encrypted=encrypt(body.api_key), base_url=body.base_url or get_settings().unifi_api_base
    )
    session.add(conn)
    session.commit()
    try:
        found = discover_connection(session, conn)
    except UnifiApiError as exc:
        conn.last_error = str(exc)
        session.commit()
        found = {"error": str(exc)}
    return {**_dump(conn, CONN_FIELDS), "discovered": found}


@router.delete("/connections/{conn_id}", status_code=204, dependencies=[Depends(require("configure"))])
def delete_connection(conn_id: int, session: Session = Depends(get_session)):
    conn = session.get(Connection, conn_id)
    if not conn:
        raise HTTPException(404)
    for model in (Site, Host):
        for row in session.scalars(select(model).where(model.connection_id == conn_id)):
            session.delete(row)
    session.delete(conn)
    session.commit()


@router.post("/connections/{conn_id}/discover", dependencies=[Depends(require("configure"))])
def rediscover(conn_id: int, session: Session = Depends(get_session)):
    conn = session.get(Connection, conn_id) or _404()
    try:
        return discover_connection(session, conn)
    except UnifiApiError as exc:
        raise HTTPException(400, str(exc))


@router.post("/connections/{conn_id}/sync", dependencies=[Depends(require("configure"))])
def sync_now(conn_id: int, session: Session = Depends(get_session)):
    conn = session.get(Connection, conn_id) or _404()
    try:
        return sync_connection(session, conn)
    except UnifiApiError as exc:
        raise HTTPException(400, str(exc))


def _404():
    raise HTTPException(404)


# -- hosts, sites, devices -----------------------------------------------------
@router.get("/hosts")
def list_hosts(session: Session = Depends(get_session)):
    rows = session.scalars(select(Host).order_by(Host.name)).all()
    return [_dump(h, ["id", "connection_id", "name", "type", "model", "ip_address", "firmware_version", "is_online", "last_seen_at"]) for h in rows]


SITE_FIELDS = ["id", "unifi_site_id", "host_id", "connection_id", "name", "description", "timezone", "monitored", "last_seen_at"]


@router.get("/sites")
def list_sites(session: Session = Depends(get_session)):
    rows = session.scalars(select(Site).order_by(Site.name)).all()
    layer = load_layer(session)
    site_comments, _ = comment_counts(session)
    out = []
    for s in rows:
        latest = session.scalars(
            select(SiteSnapshot).where(SiteSnapshot.site_id == s.id).order_by(SiteSnapshot.ts.desc()).limit(1)
        ).first()
        out.append(
            {
                **_dump(s, SITE_FIELDS),
                **site_view(s, layer),
                "comment_count": site_comments.get(s.id, 0),
                "latest": None
                if not latest
                else _dump(latest, ["ts", "total_devices", "offline_devices", "wifi_clients", "wired_clients",
                                    "guest_clients", "critical_notifications", "wan_uptime_pct", "isp_name"]),
            }
        )
    return out


class SitePatch(BaseModel):
    monitored: bool


@router.patch("/sites/{site_id}", dependencies=[Depends(require("configure"))])
def update_site(site_id: str, body: SitePatch, session: Session = Depends(get_session)):
    site = session.get(Site, site_id) or _404()
    site.monitored = body.monitored
    session.commit()
    return _dump(site, SITE_FIELDS)


@router.get("/devices")
def list_devices(site_id: str | None = None, session: Session = Depends(get_session)):
    q = select(Device)
    if site_id:
        q = q.where(Device.site_id == site_id)
    rows = session.scalars(q.order_by(Device.name)).all()
    return [
        _dump(d, ["id", "host_id", "site_id", "mac", "name", "model", "product_line", "ip", "status", "version",
                  "update_available", "updated_at"])
        for d in rows
    ]


@router.get("/stats")
def stats(session: Session = Depends(get_session)):
    since = datetime.now(timezone.utc) - timedelta(hours=24)
    by_sev = dict(
        session.execute(
            select(AlarmEvent.severity, func.count()).where(AlarmEvent.received_at >= since).group_by(AlarmEvent.severity)
        ).all()
    )
    return {
        "connections": session.scalar(select(func.count()).select_from(Connection)),
        "hosts": session.scalar(select(func.count()).select_from(Host)),
        "sites": session.scalar(select(func.count()).select_from(Site)),
        "monitored_sites": session.scalar(select(func.count()).select_from(Site).where(Site.monitored.is_(True))),
        "devices": session.scalar(select(func.count()).select_from(Device)),
        "alarms_24h": sum(by_sev.values()),
        "alarms_24h_by_severity": by_sev,
    }


# -- monitoring and dashboards ------------------------------------------------------
@router.get("/monitoring/priority")
def monitoring_priority(session: Session = Depends(get_session)):
    """Everything that needs attention across monitored sites, most urgent first."""
    return priority(session)


class WidgetIn(BaseModel):
    id: str = Field(min_length=1, max_length=60)
    type: str = Field(pattern="^(stat|gauge|line|area|bar|stacked_bar|pie|donut|table|text)$")
    title: str = Field(default="", max_length=200)
    x: int = Field(ge=0, le=48)
    y: int = Field(ge=0, le=1000)
    w: int = Field(ge=1, le=12)
    h: int = Field(ge=1, le=24)
    query: dict = Field(default_factory=lambda: {"queries": {}})
    options: dict = Field(default_factory=dict)


class DashboardIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)
    widgets: list[WidgetIn] = Field(default_factory=list, max_length=60)


DASH_FIELDS = ["id", "name", "description", "widgets", "template_key", "created_at", "updated_at"]


@router.get("/dashboards/catalogue")
def dashboard_catalogue():
    return catalogue()


@router.post("/dashboards/query")
def dashboard_query(body: WidgetQuery, session: Session = Depends(get_session)):
    try:
        return run_widget(session, body)
    except ValueError as exc:
        raise HTTPException(422, str(exc))


@router.get("/dashboards")
def list_dashboards(session: Session = Depends(get_session)):
    rows = session.scalars(select(Dashboard).order_by(Dashboard.template_key.is_(None), Dashboard.name)).all()
    return [_dump(d, ["id", "name", "description", "template_key", "updated_at"]) | {"widgets": len(d.widgets)} for d in rows]


@router.post("/dashboards", status_code=201)
def create_dashboard(body: DashboardIn, session: Session = Depends(get_session)):
    d = Dashboard(name=body.name.strip(), description=body.description, widgets=[w.model_dump() for w in body.widgets])
    session.add(d)
    session.commit()
    return _dump(d, DASH_FIELDS)


@router.get("/dashboards/{dash_id}")
def get_dashboard(dash_id: int, session: Session = Depends(get_session)):
    return _dump(session.get(Dashboard, dash_id) or _404(), DASH_FIELDS)


@router.put("/dashboards/{dash_id}")
def update_dashboard(dash_id: int, body: DashboardIn, session: Session = Depends(get_session)):
    d = session.get(Dashboard, dash_id) or _404()
    if d.template_key:
        raise HTTPException(409, "Templates are read-only; make a copy to change it")
    d.name, d.description = body.name.strip(), body.description
    d.widgets = [w.model_dump() for w in body.widgets]
    d.updated_at = utcnow()
    session.commit()
    return _dump(d, DASH_FIELDS)


@router.delete("/dashboards/{dash_id}", status_code=204)
def delete_dashboard(dash_id: int, session: Session = Depends(get_session)):
    d = session.get(Dashboard, dash_id) or _404()
    if d.template_key:
        raise HTTPException(409, "Templates can't be deleted")
    session.delete(d)
    session.commit()


# -- agents ------------------------------------------------------------------------
AGENT_FIELDS = ["id", "name", "description", "provider", "model", "system_prompt", "tools", "mcp_servers", "created_at"]
RUN_FIELDS = ["id", "agent_id", "provider", "model", "site_id", "window_start", "window_end", "prompt", "status",
              "output", "tool_calls", "error", "created_at", "finished_at"]


class AgentIn(BaseModel):
    name: str
    description: str | None = None
    provider: str | None = Field(default=None, pattern="^(anthropic|openai|ollama)$")
    model: str | None = None
    system_prompt: str
    tools: list[str] = Field(default_factory=lambda: list(TOOL_NAMES))
    mcp_servers: list[dict] = Field(default_factory=list)


@router.get("/llm/providers")
def llm_providers():
    return {"providers": PROVIDERS, "status": provider_status()}


@router.get("/agents")
def list_agents(session: Session = Depends(get_session)):
    return [_dump(a, AGENT_FIELDS) for a in session.scalars(select(Agent).order_by(Agent.id)).all()]


@router.post("/agents", status_code=201, dependencies=[Depends(require("configure"))])
def create_agent(body: AgentIn, session: Session = Depends(get_session)):
    unknown = set(body.tools) - set(TOOL_NAMES)
    if unknown:
        raise HTTPException(400, f"unknown tools: {sorted(unknown)}")
    agent = Agent(**{**body.model_dump(), "provider": body.provider or get_settings().default_llm_provider})
    session.add(agent)
    session.commit()
    return _dump(agent, AGENT_FIELDS)


class RunIn(BaseModel):
    site_id: str | None = None
    hours: int = Field(default=24, ge=1, le=24 * 31)
    start: str | None = None
    end: str | None = None
    provider: str | None = Field(default=None, pattern="^(anthropic|openai|ollama)$")
    model: str | None = None
    prompt: str | None = None
    chat: bool = False


def _execute_run(run_id: int, agent_id: int, body: RunIn, start: datetime, end: datetime) -> None:
    with SessionLocal() as s:
        agent = s.get(Agent, agent_id)
        run_agent(
            s, agent, window_start=start, window_end=end, site_id=body.site_id, prompt=body.prompt,
            provider_name=body.provider, model=body.model, run=s.get(AgentRun, run_id), chat=body.chat,
        )


@router.post("/agents/{agent_id}/run", status_code=202)
def start_run(agent_id: int, body: RunIn, background: BackgroundTasks, session: Session = Depends(get_session)):
    agent = session.get(Agent, agent_id) or _404()
    end = parse_ts(body.end) or datetime.now(timezone.utc)
    start = parse_ts(body.start) or end - timedelta(hours=body.hours)
    run = AgentRun(agent_id=agent.id, provider=body.provider or agent.provider, model=body.model or agent.model,
                   site_id=body.site_id, window_start=start, window_end=end, prompt=body.prompt or "", status="queued")
    session.add(run)
    session.commit()
    background.add_task(_execute_run, run.id, agent.id, body, start, end)
    return _dump(run, RUN_FIELDS)


@router.get("/runs")
def list_runs(agent_id: int | None = None, limit: int = 20, session: Session = Depends(get_session)):
    q = select(AgentRun)
    if agent_id:
        q = q.where(AgentRun.agent_id == agent_id)
    return [_dump(r, RUN_FIELDS) for r in session.scalars(q.order_by(AgentRun.id.desc()).limit(limit)).all()]


@router.get("/runs/{run_id}")
def get_run(run_id: int, session: Session = Depends(get_session)):
    run = session.get(AgentRun, run_id) or _404()
    return _dump(run, RUN_FIELDS)
