from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Connection(Base):
    """A UniFi Site Manager API key and the account it gives access to."""

    __tablename__ = "connections"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    api_key_encrypted: Mapped[str] = mapped_column(Text)
    base_url: Mapped[str] = mapped_column(String(300), default="https://api.ui.com")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)


class Host(Base):
    """A UniFi console (host) discovered through a connection."""

    __tablename__ = "hosts"

    id: Mapped[str] = mapped_column(String(200), primary_key=True)
    connection_id: Mapped[int] = mapped_column(ForeignKey("connections.id", ondelete="CASCADE"), index=True)
    name: Mapped[str | None] = mapped_column(String(200))
    hardware_id: Mapped[str | None] = mapped_column(String(200))
    type: Mapped[str | None] = mapped_column(String(100))
    ip_address: Mapped[str | None] = mapped_column(String(100))
    firmware_version: Mapped[str | None] = mapped_column(String(100))
    # The gateway's model, e.g. "UCG Ultra" or "UDM SE": from the console device when its
    # inventory has been polled, otherwise from the hardware the console reports.
    model: Mapped[str | None] = mapped_column(String(100))
    is_online: Mapped[bool | None] = mapped_column(Boolean)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    raw: Mapped[dict] = mapped_column(JSON, default=dict)


class Site(Base):
    """A UniFi site. ``id`` is the hub's key, ``<siteId>@<hostId>``: UniFi site IDs are only
    unique per console (consoles restored from one backup share them)."""

    __tablename__ = "sites"

    id: Mapped[str] = mapped_column(String(420), primary_key=True)
    unifi_site_id: Mapped[str] = mapped_column(String(420), index=True)
    host_id: Mapped[str | None] = mapped_column(String(200), index=True)
    connection_id: Mapped[int] = mapped_column(ForeignKey("connections.id", ondelete="CASCADE"), index=True)
    name: Mapped[str | None] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(String(300))
    timezone: Mapped[str | None] = mapped_column(String(100))
    monitored: Mapped[bool] = mapped_column(Boolean, default=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    raw: Mapped[dict] = mapped_column(JSON, default=dict)


class SiteSnapshot(Base):
    """Site health at one point in time, taken on every poll."""

    __tablename__ = "site_snapshots"

    id: Mapped[int] = mapped_column(primary_key=True)
    site_id: Mapped[str] = mapped_column(String(420), index=True)
    host_id: Mapped[str | None] = mapped_column(String(200))
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    total_devices: Mapped[int | None] = mapped_column(Integer)
    offline_devices: Mapped[int | None] = mapped_column(Integer)
    pending_update_devices: Mapped[int | None] = mapped_column(Integer)
    wifi_clients: Mapped[int | None] = mapped_column(Integer)
    wired_clients: Mapped[int | None] = mapped_column(Integer)
    guest_clients: Mapped[int | None] = mapped_column(Integer)
    critical_notifications: Mapped[int | None] = mapped_column(Integer)
    wan_uptime_pct: Mapped[float | None] = mapped_column(Float)
    tx_retry_pct: Mapped[float | None] = mapped_column(Float)
    isp_name: Mapped[str | None] = mapped_column(String(200))
    raw: Mapped[dict] = mapped_column(JSON, default=dict)


class Device(Base):
    """Latest known state of a device. Upserted on every poll."""

    __tablename__ = "devices"

    id: Mapped[str] = mapped_column(String(200), primary_key=True)
    host_id: Mapped[str] = mapped_column(String(200), index=True)
    site_id: Mapped[str | None] = mapped_column(String(420), index=True)
    mac: Mapped[str | None] = mapped_column(String(50), index=True)
    name: Mapped[str | None] = mapped_column(String(200))
    model: Mapped[str | None] = mapped_column(String(100))
    product_line: Mapped[str | None] = mapped_column(String(100))
    ip: Mapped[str | None] = mapped_column(String(100))
    status: Mapped[str | None] = mapped_column(String(50))
    version: Mapped[str | None] = mapped_column(String(100))
    firmware_status: Mapped[str | None] = mapped_column(String(100))
    update_available: Mapped[str | None] = mapped_column(String(100))
    is_console: Mapped[bool | None] = mapped_column(Boolean)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    raw: Mapped[dict] = mapped_column(JSON, default=dict)


class IspMetric(Base):
    __tablename__ = "isp_metrics"
    __table_args__ = (UniqueConstraint("site_id", "ts", "interval", name="uq_isp_metric"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    site_id: Mapped[str] = mapped_column(String(420), index=True)
    host_id: Mapped[str | None] = mapped_column(String(200))
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    interval: Mapped[str] = mapped_column(String(10), default="5m")
    avg_latency_ms: Mapped[float | None] = mapped_column(Float)
    max_latency_ms: Mapped[float | None] = mapped_column(Float)
    packet_loss_pct: Mapped[float | None] = mapped_column(Float)
    download_kbps: Mapped[float | None] = mapped_column(Float)
    upload_kbps: Mapped[float | None] = mapped_column(Float)
    uptime_pct: Mapped[float | None] = mapped_column(Float)
    downtime_s: Mapped[float | None] = mapped_column(Float)
    isp_name: Mapped[str | None] = mapped_column(String(200))
    raw: Mapped[dict] = mapped_column(JSON, default=dict)


class AlarmEvent(Base):
    """One received UniFi alarm webhook, with its key fields mapped to columns."""

    __tablename__ = "alarm_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    event_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    source: Mapped[str | None] = mapped_column(String(50))
    alarm_name: Mapped[str | None] = mapped_column(String(300), index=True)
    event_key: Mapped[str | None] = mapped_column(String(200), index=True)
    severity: Mapped[str | None] = mapped_column(String(30))
    device_mac: Mapped[str | None] = mapped_column(String(50), index=True)
    device_name: Mapped[str | None] = mapped_column(String(200))
    site_id: Mapped[str | None] = mapped_column(String(420), index=True)
    host_id: Mapped[str | None] = mapped_column(String(200))
    message: Mapped[str | None] = mapped_column(Text)
    link: Mapped[str | None] = mapped_column(Text)
    payload_hash: Mapped[str] = mapped_column(String(64), unique=True)
    raw: Mapped[dict] = mapped_column(JSON, default=dict)


class AlarmComment(Base):
    __tablename__ = "alarm_comments"

    id: Mapped[int] = mapped_column(primary_key=True)
    alarm_id: Mapped[int] = mapped_column(ForeignKey("alarm_events.id", ondelete="CASCADE"), index=True)
    text: Mapped[str] = mapped_column(Text)
    author: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class InvestigationCase(Base):
    __tablename__ = "investigation_cases"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    labels: Mapped[str] = mapped_column(Text, default="")
    # Opening statement of the report: the problem, the question or the purpose of the case.
    summary: Mapped[str] = mapped_column(Text, default="")
    blocks: Mapped[list] = mapped_column(JSON, default=list)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    created_by: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Dashboard(Base):
    """A native dashboard: a grid of widgets, each with its own queries and chart options."""

    __tablename__ = "dashboards"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    widgets: Mapped[list] = mapped_column(JSON, default=list)
    # Templates ship with the hub and are refreshed on upgrade; copy one to customise it.
    template_key: Mapped[str | None] = mapped_column(String(100), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Agent(Base):
    __tablename__ = "agents"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True)
    description: Mapped[str | None] = mapped_column(Text)
    provider: Mapped[str] = mapped_column(String(30))  # anthropic | openai | ollama
    model: Mapped[str | None] = mapped_column(String(100))
    system_prompt: Mapped[str] = mapped_column(Text)
    tools: Mapped[list] = mapped_column(JSON, default=list)
    # Reserved for the next iteration: MCP servers whose tools the agent may use.
    mcp_servers: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AgentRun(Base):
    __tablename__ = "agent_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    agent_id: Mapped[int] = mapped_column(ForeignKey("agents.id", ondelete="CASCADE"), index=True)
    provider: Mapped[str] = mapped_column(String(30))
    model: Mapped[str | None] = mapped_column(String(100))
    site_id: Mapped[str | None] = mapped_column(String(420), index=True)
    window_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    window_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    prompt: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="running")
    output: Mapped[str | None] = mapped_column(Text)
    tool_calls: Mapped[list] = mapped_column(JSON, default=list)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Role(Base):
    """A named set of permissions (see ``auth.PERMISSIONS``). Built-in roles can't be deleted."""

    __tablename__ = "roles"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    description: Mapped[str] = mapped_column(Text, default="")
    permissions: Mapped[list] = mapped_column(JSON, default=list)
    builtin: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(100), unique=True)
    display_name: Mapped[str] = mapped_column(String(200), default="")
    password_hash: Mapped[str] = mapped_column(String(300))
    role_id: Mapped[int] = mapped_column(ForeignKey("roles.id"), index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class UserSession(Base):
    """A signed-in browser. Only a hash of the cookie token is stored."""

    __tablename__ = "user_sessions"

    id: Mapped[int] = mapped_column(primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AppSetting(Base):
    """A hub setting changed under Administration. Overrides the .env value; secrets are encrypted."""

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_by: Mapped[str | None] = mapped_column(String(100))


# -- the hub's own layer over UniFi data -----------------------------------------------
# UniFi stays the source of truth: these tables never change a synced or received row. The
# hub shows the source value with these applied on top, in increasing order of influence:
# alarm rules (per alarm type) < overlays (names, descriptions, flags per object) < mutes.


class Overlay(Base):
    """Hub-side edits to one site or alarm: a display name, a description and a flag."""

    __tablename__ = "overlays"
    __table_args__ = (UniqueConstraint("object_type", "object_key", name="uq_overlay_object"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    object_type: Mapped[str] = mapped_column(String(20))  # site | alarm
    object_key: Mapped[str] = mapped_column(String(420))  # site key or alarm id
    name: Mapped[str | None] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    flagged: Mapped[bool] = mapped_column(Boolean, default=False)
    flag_level: Mapped[str] = mapped_column(String(20), default="warning")  # warning | critical
    flag_note: Mapped[str | None] = mapped_column(Text)
    flagged_by: Mapped[str | None] = mapped_column(String(200))
    flagged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_by: Mapped[str | None] = mapped_column(String(200))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class SiteComment(Base):
    __tablename__ = "site_comments"

    id: Mapped[int] = mapped_column(primary_key=True)
    site_id: Mapped[str] = mapped_column(String(420), index=True)
    text: Mapped[str] = mapped_column(Text)
    author: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Mute(Base):
    """Hides one issue (by fingerprint) from the Monitor view without touching its data.

    ``until_clear`` lasts while the issue is present and is removed when it clears, so the
    next occurrence shows again; ``until`` lasts to a date; ``permanent`` until unmuted.
    """

    __tablename__ = "mutes"

    id: Mapped[int] = mapped_column(primary_key=True)
    fingerprint: Mapped[str] = mapped_column(String(600), unique=True)
    mode: Mapped[str] = mapped_column(String(20))  # until_clear | until | permanent
    until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reason: Mapped[str | None] = mapped_column(Text)
    # What was muted, as it read then, so the list stays readable after the issue is gone.
    title: Mapped[str | None] = mapped_column(String(300))
    site_id: Mapped[str | None] = mapped_column(String(420), index=True)
    created_by: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_active_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AlarmRule(Base):
    """How the hub presents one alarm type: its name, severity, which details show and where
    to find its site. Matched on the alarm's type key (UniFi event key, else alarm name)."""

    __tablename__ = "alarm_rules"

    id: Mapped[int] = mapped_column(primary_key=True)
    match_key: Mapped[str] = mapped_column(String(300), unique=True)
    display_name: Mapped[str | None] = mapped_column(String(300))
    severity: Mapped[str | None] = mapped_column(String(30))
    description: Mapped[str | None] = mapped_column(Text)
    # Fields shown with the alarm, in order: standard fields ("device", "site", "message")
    # or "param:<name>" for a payload parameter. Empty keeps the default set.
    visible_fields: Mapped[list] = mapped_column(JSON, default=list)
    # Payload parameter that names the alarm's console or site, for alarms UniFi sends
    # without a device the hub knows (e.g. "UNIFIhost").
    site_param: Mapped[str | None] = mapped_column(String(200))
    device_param: Mapped[str | None] = mapped_column(String(200))
    updated_by: Mapped[str | None] = mapped_column(String(200))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class GrafanaLink(Base):
    """A Grafana dashboard pinned to the hub's Dashboards page (besides those tagged "hub")."""

    __tablename__ = "grafana_links"

    id: Mapped[int] = mapped_column(primary_key=True)
    uid: Mapped[str] = mapped_column(String(100), unique=True)
    title: Mapped[str] = mapped_column(String(300))
    added_by: Mapped[str | None] = mapped_column(String(200))
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
