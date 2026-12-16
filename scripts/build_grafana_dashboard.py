"""Generates grafana/dashboards/unifi-site-overview.json (run after editing panels)."""
import json
from pathlib import Path

DS = {"type": "grafana-postgresql-datasource", "uid": "hub-postgres"}
ALARM_SITE = (
    "(a.site_id = '$site' OR a.device_mac IN (SELECT mac FROM devices WHERE site_id = '$site')"
    " OR a.host_id = (SELECT host_id FROM sites WHERE id = '$site'))"
)
# Same picker as hub-made Grafana dashboards (backend/app/grafana.py): the hub's site name,
# including renames made in the hub, and the gateway model.
SITE_VARIABLE_SQL = (
    "SELECT s.id AS __value, coalesce(o.name, s.name, s.id) || coalesce(' · ' || h.model, '') AS __text "
    "FROM sites s LEFT JOIN hosts h ON h.id = s.host_id "
    "LEFT JOIN overlays o ON o.object_type = 'site' AND o.object_key = s.id "
    "WHERE s.monitored ORDER BY 2"
)
LATEST = "SELECT {cols} FROM site_snapshots WHERE site_id = '$site' ORDER BY ts DESC LIMIT 1"

panels = []
_id = 0


def panel(kind, title, x, y, w, h, sql, fmt="table", **extra):
    global _id
    _id += 1
    p = {
        "id": _id, "type": kind, "title": title, "datasource": DS,
        "gridPos": {"x": x, "y": y, "w": w, "h": h},
        "targets": [{"refId": "A", "datasource": DS, "rawQuery": True, "editorMode": "code", "format": fmt, "rawSql": sql}],
    }
    p.update(extra)
    panels.append(p)
    return p


def stat(title, x, sql, unit="none", thresholds=None):
    steps = thresholds or [{"color": "green", "value": None}]
    panel("stat", title, x, 0, 4, 4, sql, fieldConfig={"defaults": {"unit": unit, "thresholds": {"mode": "absolute", "steps": steps}}, "overrides": []},
          options={"reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False}, "colorMode": "background", "graphMode": "none", "textMode": "value"})


red_if_any = [{"color": "green", "value": None}, {"color": "red", "value": 1}]
stat("Devices", 0, LATEST.format(cols="total_devices"))
stat("Offline devices", 4, LATEST.format(cols="offline_devices"), thresholds=red_if_any)
stat("Clients", 8, LATEST.format(cols="coalesce(wifi_clients,0) + coalesce(wired_clients,0) AS clients"))
stat("WAN uptime", 12, LATEST.format(cols="wan_uptime_pct"), unit="percent",
     thresholds=[{"color": "red", "value": None}, {"color": "orange", "value": 99}, {"color": "green", "value": 99.9}])
stat("Alarms (range)", 16, f"SELECT count(*) FROM alarm_events a WHERE $__timeFilter(a.received_at) AND {ALARM_SITE}",
     thresholds=[{"color": "green", "value": None}, {"color": "orange", "value": 1}])
stat("Critical alarms (range)", 20, f"SELECT count(*) FROM alarm_events a WHERE $__timeFilter(a.received_at) AND a.severity = 'critical' AND {ALARM_SITE}",
     thresholds=red_if_any)

panel("timeseries", "Clients", 0, 4, 12, 8,
      "SELECT ts AS time, wifi_clients AS \"Wi-Fi\", wired_clients AS \"Wired\", guest_clients AS \"Guest\" "
      "FROM site_snapshots WHERE site_id = '$site' AND $__timeFilter(ts) ORDER BY ts", fmt="time_series")
panel("timeseries", "Devices offline vs total", 12, 4, 12, 8,
      "SELECT ts AS time, total_devices AS \"Total\", offline_devices AS \"Offline\", pending_update_devices AS \"Update pending\" "
      "FROM site_snapshots WHERE site_id = '$site' AND $__timeFilter(ts) ORDER BY ts", fmt="time_series")
panel("barchart", "Alarms per hour by severity", 0, 12, 16, 8,
      "SELECT to_char(date_trunc('hour', a.received_at), 'MM-DD HH24:00') AS hour, "
      "count(*) FILTER (WHERE a.severity='critical') AS critical, count(*) FILTER (WHERE a.severity='warning') AS warning, "
      f"count(*) FILTER (WHERE a.severity='info') AS info FROM alarm_events a WHERE $__timeFilter(a.received_at) AND {ALARM_SITE} "
      "GROUP BY 1 ORDER BY 1",
      options={"stacking": "normal", "xTickLabelRotation": -45, "legend": {"displayMode": "list", "placement": "bottom", "showLegend": True}},
      fieldConfig={"defaults": {}, "overrides": [
          {"matcher": {"id": "byName", "options": n}, "properties": [{"id": "color", "value": {"mode": "fixed", "fixedColor": c}}]}
          for n, c in (("critical", "red"), ("warning", "orange"), ("info", "blue"))]})
panel("piechart", "Alarms by type", 16, 12, 8, 8,
      f"SELECT coalesce(a.alarm_name, a.event_key, 'unknown') AS metric, count(*) AS value FROM alarm_events a "
      f"WHERE $__timeFilter(a.received_at) AND {ALARM_SITE} GROUP BY 1 ORDER BY 2 DESC LIMIT 10",
      options={"reduceOptions": {"calcs": ["lastNotNull"], "values": True}, "pieType": "donut", "legend": {"displayMode": "table", "placement": "right", "values": ["value"]}})
panel("timeseries", "ISP latency and packet loss", 0, 20, 12, 8,
      "SELECT ts AS time, avg_latency_ms AS \"Avg latency\", max_latency_ms AS \"Max latency\", packet_loss_pct AS \"Packet loss %\" "
      "FROM isp_metrics WHERE site_id = '$site' AND $__timeFilter(ts) ORDER BY ts", fmt="time_series",
      fieldConfig={"defaults": {"unit": "ms"}, "overrides": [{"matcher": {"id": "byName", "options": "Packet loss %"},
                   "properties": [{"id": "unit", "value": "percent"}, {"id": "custom.axisPlacement", "value": "right"}]}]})
panel("timeseries", "ISP throughput", 12, 20, 12, 8,
      "SELECT ts AS time, download_kbps * 1000 AS \"Download\", upload_kbps * 1000 AS \"Upload\" "
      "FROM isp_metrics WHERE site_id = '$site' AND $__timeFilter(ts) ORDER BY ts", fmt="time_series",
      fieldConfig={"defaults": {"unit": "bps"}, "overrides": []})
panel("table", "Latest alarms", 0, 28, 24, 9,
      "SELECT a.received_at AS \"Received\", a.severity AS \"Severity\", coalesce(a.alarm_name, a.event_key) AS \"Alarm\", "
      "coalesce(a.device_name, a.device_mac) AS \"Device\", a.message AS \"Message\" FROM alarm_events a "
      f"WHERE $__timeFilter(a.received_at) AND {ALARM_SITE} ORDER BY a.received_at DESC LIMIT 200",
      fieldConfig={"defaults": {}, "overrides": [{"matcher": {"id": "byName", "options": "Severity"}, "properties": [
          {"id": "custom.cellOptions", "value": {"type": "color-background"}},
          {"id": "mappings", "value": [{"type": "value", "options": {"critical": {"color": "red", "index": 0}, "warning": {"color": "orange", "index": 1}, "info": {"color": "blue", "index": 2}}}]}]}]})
panel("table", "Devices", 0, 37, 24, 9,
      "SELECT name AS \"Name\", model AS \"Model\", product_line AS \"Line\", ip AS \"IP\", status AS \"Status\", version AS \"Firmware\", "
      "update_available AS \"Update available\", updated_at AS \"Updated\" FROM devices "
      "WHERE site_id = '$site' OR host_id = (SELECT host_id FROM sites WHERE id = '$site') ORDER BY status DESC, name")

dashboard = {
    "uid": "unifi-site-overview",
    "title": "UniFi Site Overview",
    "tags": ["unifi", "template", "hub"],
    "timezone": "browser",
    "schemaVersion": 39,
    "refresh": "1m",
    "time": {"from": "now-24h", "to": "now"},
    "templating": {"list": [{
        "name": "site", "label": "Site", "type": "query", "datasource": DS,
        "query": SITE_VARIABLE_SQL, "definition": SITE_VARIABLE_SQL,
        "refresh": 1, "includeAll": False, "multi": False,
    }]},
    "panels": panels,
}
out = Path(__file__).resolve().parent.parent / "grafana" / "dashboards" / "unifi-site-overview.json"
out.write_text(json.dumps(dashboard, indent=2) + "\n", encoding="utf-8")
print("wrote", out)
