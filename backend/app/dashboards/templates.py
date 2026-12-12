"""Dashboards that ship with the hub. Seeded on start and refreshed when the hub is upgraded."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Dashboard, utcnow


def _q(source, metric="count", agg="count", **kw):
    return {"source": source, "metric": metric, "agg": agg, **kw}


def w(id, type, title, x, y, w_, h, queries=None, expression=None, **options):
    return {"id": id, "type": type, "title": title, "x": x, "y": y, "w": w_, "h": h,
            "query": {"queries": queries or {}, "expression": expression}, "options": options}


TEMPLATES = {
    "estate-overview": {
        "name": "Estate overview",
        "description": "Clients, devices, ISP quality and alarms across every monitored site.",
        "widgets": [
            w("clients", "stat", "Clients now", 0, 0, 3, 2,
              {"A": _q("site_health", "wifi_clients", "last"), "B": _q("site_health", "wired_clients", "last")}, "A + B"),
            w("offline", "stat", "Devices offline now", 3, 0, 3, 2, {"A": _q("site_health", "offline_devices", "last")},
              thresholds=[{"value": 1, "level": "critical"}]),
            w("alarms24", "stat", "Alarms, last 24 h", 6, 0, 3, 2, {"A": _q("alarms", range_hours=24)},
              thresholds=[{"value": 1, "level": "warning"}, {"value": 20, "level": "critical"}]),
            w("wan", "gauge", "WAN uptime, 24 h", 9, 0, 3, 4, {"A": _q("site_health", "wan_uptime_pct", "avg")},
              unit="%", min=90, max=100),
            w("clients-time", "area", "Clients by site", 0, 2, 9, 4,
              {"A": _q("site_health", "wifi_clients", "avg", group_by="time", split_by="site_id", range_hours=48),
               "B": _q("site_health", "wired_clients", "avg", group_by="time", split_by="site_id", range_hours=48)}, "A + B"),
            w("latency", "line", "ISP latency (ms)", 0, 6, 6, 4,
              {"A": _q("isp", "avg_latency_ms", "avg", group_by="time", split_by="site_id", range_hours=24)}, unit="ms"),
            w("loss", "line", "Packet loss (%)", 6, 6, 6, 4,
              {"A": _q("isp", "packet_loss_pct", "max", group_by="time", split_by="site_id", range_hours=24)}, unit="%"),
            w("alarms-time", "stacked_bar", "Alarms by severity", 0, 10, 8, 4,
              {"A": _q("alarms", group_by="time", split_by="severity", range_hours=168, bucket="6h")}),
            w("alarms-sev", "donut", "Alarm mix, 7 days", 8, 10, 4, 4, {"A": _q("alarms", group_by="severity", range_hours=168)}),
            w("top-alarms", "bar", "Most frequent alarms, 7 days", 0, 14, 6, 4,
              {"A": _q("alarms", group_by="alarm_name", range_hours=168, limit=10)}),
            w("models", "table", "Devices by model", 6, 14, 6, 4, {"A": _q("devices", group_by="model", limit=50)}),
        ],
    },
    "isp-quality": {
        "name": "ISP quality",
        "description": "Latency, packet loss, throughput and uptime per site from UniFi ISP metrics.",
        "widgets": [
            w("lat", "stat", "Average latency, 24 h", 0, 0, 3, 2, {"A": _q("isp", "avg_latency_ms", "avg")}, unit="ms",
              thresholds=[{"value": 60, "level": "warning"}, {"value": 120, "level": "critical"}]),
            w("loss", "stat", "Worst packet loss, 24 h", 3, 0, 3, 2, {"A": _q("isp", "packet_loss_pct", "max")}, unit="%",
              thresholds=[{"value": 1, "level": "warning"}, {"value": 5, "level": "critical"}]),
            w("up", "stat", "Uptime, 24 h", 6, 0, 3, 2, {"A": _q("isp", "uptime_pct", "avg")}, unit="%", decimals=2),
            w("down", "stat", "Downtime, 24 h", 9, 0, 3, 2, {"A": _q("isp", "downtime_s", "sum")}, unit="s"),
            w("lat-t", "line", "Latency by site (ms)", 0, 2, 12, 4,
              {"A": _q("isp", "avg_latency_ms", "avg", group_by="time", split_by="site_id")}, unit="ms"),
            w("dl", "area", "Download (Mbps)", 0, 6, 6, 4,
              {"A": _q("isp", "download_kbps", "avg", group_by="time", split_by="site_id")}, "A / 1000", unit="Mbps"),
            w("ul", "area", "Upload (Mbps)", 6, 6, 6, 4,
              {"A": _q("isp", "upload_kbps", "avg", group_by="time", split_by="site_id")}, "A / 1000", unit="Mbps"),
            w("loss-site", "bar", "Average packet loss by site, 7 days", 0, 10, 12, 4,
              {"A": _q("isp", "packet_loss_pct", "avg", group_by="site_id", range_hours=168)}, unit="%"),
        ],
    },
}


def seed_templates(session: Session) -> None:
    for key, t in TEMPLATES.items():
        row = session.scalars(select(Dashboard).where(Dashboard.template_key == key)).first()
        if row is None:
            session.add(Dashboard(template_key=key, **t))
        elif row.widgets != t["widgets"] or row.name != t["name"]:
            row.name, row.description, row.widgets, row.updated_at = t["name"], t["description"], t["widgets"], utcnow()
    session.commit()
