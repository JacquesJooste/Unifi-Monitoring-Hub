"""Hub data exposed as agent tools.

Every tool reads from the hub's own tables, so agents work the same whichever
LLM provider runs them. The same functions can later be published as an MCP server.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..models import AlarmEvent, Device, IspMetric, Site, SiteSnapshot
from ..unifi.sync import parse_ts
from .base import ToolSpec

_WINDOW_PROPS = {
    "start": {"type": "string", "description": "Window start, ISO 8601 UTC. Defaults to the run's window."},
    "end": {"type": "string", "description": "Window end, ISO 8601 UTC. Defaults to the run's window."},
}


def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _stats(values: list[float]) -> dict | None:
    vals = [v for v in values if v is not None]
    if not vals:
        return None
    return {"min": min(vals), "max": max(vals), "avg": round(sum(vals) / len(vals), 2), "samples": len(vals)}


class HubTools:
    def __init__(self, session: Session, default_start: datetime, default_end: datetime, default_site: str | None = None):
        self.s = session
        self.start = default_start
        self.end = default_end
        self.site = default_site

    # -- helpers ---------------------------------------------------------
    def _window(self, args: dict) -> tuple[datetime, datetime]:
        return parse_ts(args.get("start")) or self.start, parse_ts(args.get("end")) or self.end

    def _site_id(self, args: dict) -> str | None:
        return args.get("site_id") or self.site

    def _alarm_filter(self, site_id: str | None):
        if not site_id:
            return None
        site = self.s.get(Site, site_id)
        macs = [m for m in self.s.scalars(select(Device.mac).where(Device.site_id == site_id)) if m]
        clauses = [AlarmEvent.site_id == site_id]
        if macs:
            clauses.append(AlarmEvent.device_mac.in_(macs))
        if site and site.host_id:
            clauses.append(AlarmEvent.host_id == site.host_id)
        return or_(*clauses)

    # -- tools -----------------------------------------------------------
    def list_sites(self, args: dict) -> list[dict]:
        from ..hublayer import load_layer, site_view

        layer = load_layer(self.s)
        out = []
        for r in sorted(layer.sites.values(), key=lambda r: layer.site_name(r.id) or ""):
            view = site_view(r, layer)
            o = view["overlay"] or {}
            out.append({"site_id": r.id, "unifi_site_id": r.unifi_site_id, "name": view["display_name"], "unifi_name": r.name,
                        "gateway_model": view["gateway_model"], "host_id": r.host_id, "timezone": r.timezone,
                        "monitored": r.monitored, "operator_notes": o.get("description"),
                        "flagged": o.get("flag_note") or bool(o.get("flagged"))})
        return out

    def get_site_health(self, args: dict) -> dict:
        site_id = self._site_id(args)
        start, end = self._window(args)
        snaps = self.s.scalars(
            select(SiteSnapshot)
            .where(SiteSnapshot.site_id == site_id, SiteSnapshot.ts >= start, SiteSnapshot.ts <= end)
            .order_by(SiteSnapshot.ts)
        ).all()
        latest = self.s.scalars(
            select(SiteSnapshot).where(SiteSnapshot.site_id == site_id).order_by(SiteSnapshot.ts.desc()).limit(1)
        ).first()
        site = self.s.get(Site, site_id) if site_id else None
        return {
            "site": {"site_id": site_id, "name": _site_name(self.s, site), "timezone": site.timezone if site else None},
            "window": {"start": start, "end": end, "snapshots": len(snaps)},
            "latest": None
            if not latest
            else {
                "ts": latest.ts,
                "total_devices": latest.total_devices,
                "offline_devices": latest.offline_devices,
                "pending_update_devices": latest.pending_update_devices,
                "wifi_clients": latest.wifi_clients,
                "wired_clients": latest.wired_clients,
                "guest_clients": latest.guest_clients,
                "critical_notifications": latest.critical_notifications,
                "wan_uptime_pct": latest.wan_uptime_pct,
                "isp": latest.isp_name,
                "internet_issues": (latest.raw or {}).get("internetIssues"),
            },
            "trend": {
                "offline_devices": _stats([x.offline_devices for x in snaps]),
                "clients_total": _stats([(x.wifi_clients or 0) + (x.wired_clients or 0) for x in snaps]),
                "wan_uptime_pct": _stats([x.wan_uptime_pct for x in snaps]),
                "critical_notifications": _stats([x.critical_notifications for x in snaps]),
            },
        }

    def get_alarms(self, args: dict) -> dict:
        start, end = self._window(args)
        limit = min(int(args.get("limit") or 50), 200)
        q = select(AlarmEvent).where(AlarmEvent.received_at >= start, AlarmEvent.received_at <= end)
        flt = self._alarm_filter(self._site_id(args))
        if flt is not None:
            q = q.where(flt)
        if args.get("severity"):
            q = q.where(AlarmEvent.severity == args["severity"])
        rows = self.s.scalars(q.order_by(AlarmEvent.received_at.desc()).limit(limit)).all()
        return {
            "count": len(rows),
            "alarms": [
                {
                    "time": r.event_time or r.received_at,
                    "name": r.alarm_name,
                    "key": r.event_key,
                    "severity": r.severity,
                    "device": r.device_name or r.device_mac,
                    "message": r.message,
                }
                for r in rows
            ],
        }

    def get_alarm_stats(self, args: dict) -> dict:
        start, end = self._window(args)
        q = select(AlarmEvent).where(AlarmEvent.received_at >= start, AlarmEvent.received_at <= end)
        flt = self._alarm_filter(self._site_id(args))
        if flt is not None:
            q = q.where(flt)
        rows = self.s.scalars(q).all()
        per_hour = Counter(_aware(r.received_at).strftime("%Y-%m-%d %H:00") for r in rows)
        return {
            "total": len(rows),
            "by_severity": Counter(r.severity for r in rows),
            "by_alarm": Counter(r.alarm_name or r.event_key for r in rows).most_common(15),
            "by_device": Counter(r.device_name or r.device_mac for r in rows if r.device_name or r.device_mac).most_common(10),
            "busiest_hours": per_hour.most_common(5),
        }

    def get_devices(self, args: dict) -> dict:
        site_id = self._site_id(args)
        q = select(Device)
        if site_id:
            site = self.s.get(Site, site_id)
            q = q.where(or_(Device.site_id == site_id, Device.host_id == (site.host_id if site else None)))
        if args.get("status"):
            q = q.where(Device.status == args["status"])
        rows = self.s.scalars(q.order_by(Device.name)).all()
        return {
            "count": len(rows),
            "by_status": Counter(r.status for r in rows),
            "updates_available": sum(1 for r in rows if r.update_available),
            "devices": [
                {
                    "name": r.name,
                    "model": r.model,
                    "product_line": r.product_line,
                    "status": r.status,
                    "version": r.version,
                    "update_available": r.update_available,
                    "mac": r.mac,
                }
                for r in rows[:100]
            ],
        }

    def get_isp_metrics(self, args: dict) -> dict:
        site_id = self._site_id(args)
        start, end = self._window(args)
        rows = self.s.scalars(
            select(IspMetric)
            .where(IspMetric.site_id == site_id, IspMetric.ts >= start, IspMetric.ts <= end)
            .order_by(IspMetric.ts)
        ).all()
        worst = sorted(rows, key=lambda r: (r.packet_loss_pct or 0, r.max_latency_ms or 0), reverse=True)[:5]
        return {
            "samples": len(rows),
            "isp": rows[-1].isp_name if rows else None,
            "avg_latency_ms": _stats([r.avg_latency_ms for r in rows]),
            "max_latency_ms": _stats([r.max_latency_ms for r in rows]),
            "packet_loss_pct": _stats([r.packet_loss_pct for r in rows]),
            "download_kbps": _stats([r.download_kbps for r in rows]),
            "upload_kbps": _stats([r.upload_kbps for r in rows]),
            "total_downtime_s": sum(r.downtime_s or 0 for r in rows),
            "worst_periods": [
                {"ts": r.ts, "packet_loss_pct": r.packet_loss_pct, "max_latency_ms": r.max_latency_ms, "downtime_s": r.downtime_s}
                for r in worst
            ],
        }

    # -- registry --------------------------------------------------------
    def specs(self, names: list[str] | None = None) -> list[ToolSpec]:
        site_prop = {"site_id": {"type": "string", "description": "UniFi site ID. Defaults to the run's site."}}
        all_specs = [
            ToolSpec("list_sites", "List the UniFi sites known to the hub and whether they are monitored.",
                     {"type": "object", "properties": {}}, self.list_sites),
            ToolSpec("get_site_health",
                     "Latest health snapshot for a site (devices online/offline, clients, WAN uptime, ISP, internet issues) plus min/max/avg trends over the window.",
                     {"type": "object", "properties": {**site_prop, **_WINDOW_PROPS}}, self.get_site_health),
            ToolSpec("get_alarm_stats",
                     "Aggregated alarm counts for a site over the window: by severity, alarm type, device and busiest hours.",
                     {"type": "object", "properties": {**site_prop, **_WINDOW_PROPS}}, self.get_alarm_stats),
            ToolSpec("get_alarms", "Most recent individual alarms for a site in the window, newest first.",
                     {"type": "object", "properties": {**site_prop, **_WINDOW_PROPS,
                      "severity": {"type": "string", "enum": ["critical", "warning", "info"]},
                      "limit": {"type": "integer", "description": "Max alarms, up to 200. Default 50."}}},
                     self.get_alarms),
            ToolSpec("get_devices", "Device inventory for a site: status, model, firmware and pending updates.",
                     {"type": "object", "properties": {**site_prop,
                      "status": {"type": "string", "description": "Filter, e.g. online or offline."}}},
                     self.get_devices),
            ToolSpec("get_isp_metrics",
                     "ISP/WAN quality for a site over the window: latency, packet loss, throughput, downtime and the worst periods.",
                     {"type": "object", "properties": {**site_prop, **_WINDOW_PROPS}}, self.get_isp_metrics),
        ]
        if names:
            return [t for t in all_specs if t.name in set(names)]
        return all_specs


TOOL_NAMES = ["list_sites", "get_site_health", "get_alarm_stats", "get_alarms", "get_devices", "get_isp_metrics"]


def default_window(hours: int = 24) -> tuple[datetime, datetime]:
    end = datetime.now(timezone.utc)
    return end - timedelta(hours=hours), end


def _site_name(session, site) -> str | None:
    """The site's name as the hub shows it (a rename made in the hub wins)."""
    if site is None:
        return None
    from ..models import Overlay

    o = session.scalars(select(Overlay).where(Overlay.object_type == "site", Overlay.object_key == site.id)).first()
    return (o.name if o and o.name else None) or site.name
