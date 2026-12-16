"""Grafana, seen from the hub.

Grafana keeps its dashboards in its own database; the hub doesn't copy them. A Grafana
dashboard appears on the hub's Dashboards page when it is either

- **tagged ``hub``** in Grafana (Dashboard settings → Tags), or
- **pinned** from the hub (Dashboards → Grafana → Show in hub), stored in ``grafana_links``.

The hub reads the list through Grafana's HTTP API (``/api/search``), authenticated with a
service account token or Grafana's admin account. Opening one embeds Grafana's own page.
"""
from __future__ import annotations

import re
from typing import Any

import httpx

from .config import get_settings

HUB_TAG = "hub"
DATASOURCE = {"type": "grafana-postgresql-datasource", "uid": "hub-postgres"}

# The site picker every hub-made Grafana dashboard uses: monitored sites by their hub name
# (renames in the hub apply) with the gateway model, e.g. "Client A HQ · UCG Ultra".
SITE_VARIABLE_SQL = (
    "SELECT s.id AS __value, coalesce(o.name, s.name, s.id) || coalesce(' · ' || h.model, '') AS __text "
    "FROM sites s LEFT JOIN hosts h ON h.id = s.host_id "
    "LEFT JOIN overlays o ON o.object_type = 'site' AND o.object_key = s.id "
    "WHERE s.monitored ORDER BY 2"
)


class GrafanaError(Exception):
    pass


def api_url() -> str:
    s = get_settings()
    return (s.grafana_api_url or s.grafana_public_url or "").rstrip("/")


def public_url() -> str:
    return (get_settings().grafana_public_url or "").rstrip("/")


def auth_mode() -> str:
    s = get_settings()
    if s.grafana_api_token:
        return "token"
    if s.grafana_admin_password:
        return "admin"
    return "none"


def _client() -> httpx.Client:
    s = get_settings()
    if not api_url():
        raise GrafanaError("No Grafana address is set (Administration → Settings → Grafana address).")
    headers, auth = {"Accept": "application/json"}, None
    if s.grafana_api_token:
        headers["Authorization"] = f"Bearer {s.grafana_api_token}"
    elif s.grafana_admin_password:
        auth = (s.grafana_admin_user or "admin", s.grafana_admin_password)
    else:
        raise GrafanaError("The hub has no way to sign in to Grafana. Add a Grafana service account token under "
                           "Administration → Settings, or put GRAFANA_ADMIN_PASSWORD in the hub's .env.")
    return httpx.Client(base_url=api_url(), headers=headers, auth=auth, timeout=6.0)


def _request(method: str, path: str, **kw) -> Any:
    try:
        with _client() as c:
            r = c.request(method, path, **kw)
    except httpx.HTTPError as exc:
        raise GrafanaError(f"Grafana isn't reachable at {api_url()}: {exc.__class__.__name__}. "
                           "In docker compose the hub reaches it at http://grafana:3000 (Grafana API address).") from exc
    if r.status_code in (401, 403):
        raise GrafanaError("Grafana refused the hub's credentials. Check the service account token, or the admin password "
                           "(Grafana keeps the password it was first started with).")
    if r.status_code >= 400:
        try:
            detail = r.json().get("message") or r.text
        except ValueError:
            detail = r.text
        raise GrafanaError(f"Grafana answered {r.status_code}: {detail[:300]}")
    return r.json() if r.content else None


def list_dashboards() -> list[dict]:
    items = _request("GET", "/api/search", params={"type": "dash-db", "limit": 5000}) or []
    out = []
    for d in items:
        tags = [t for t in d.get("tags") or [] if isinstance(t, str)]
        out.append({"uid": d.get("uid"), "title": d.get("title") or d.get("uid"), "path": d.get("url") or f"/d/{d.get('uid')}",
                    "folder": d.get("folderTitle") or "General", "tags": tags,
                    "tagged": any(t.lower() == HUB_TAG for t in tags)})
    return out


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "dashboard"


def starter_dashboard(title: str) -> dict:
    """A new Grafana dashboard wired to the hub: tagged ``hub`` (so it shows in the hub straight
    away), the hub's database as data source, the site picker and two example panels to edit."""
    q = {"refId": "A", "datasource": DATASOURCE, "rawQuery": True, "editorMode": "code"}
    return {
        "title": title,
        "tags": [HUB_TAG],
        "timezone": "browser",
        "schemaVersion": 39,
        "time": {"from": "now-24h", "to": "now"},
        "refresh": "1m",
        "templating": {"list": [{
            "name": "site", "label": "Site", "type": "query", "datasource": DATASOURCE,
            "query": SITE_VARIABLE_SQL, "definition": SITE_VARIABLE_SQL, "refresh": 1, "includeAll": False, "multi": False,
        }]},
        "panels": [
            {"id": 1, "type": "timeseries", "title": "Clients", "datasource": DATASOURCE,
             "gridPos": {"x": 0, "y": 0, "w": 12, "h": 8},
             "targets": [{**q, "format": "time_series",
                          "rawSql": "SELECT ts AS time, wifi_clients AS \"Wi-Fi\", wired_clients AS \"Wired\" FROM site_snapshots "
                                    "WHERE site_id = '$site' AND $__timeFilter(ts) ORDER BY ts"}]},
            {"id": 2, "type": "timeseries", "title": "ISP latency", "datasource": DATASOURCE,
             "gridPos": {"x": 12, "y": 0, "w": 12, "h": 8},
             "fieldConfig": {"defaults": {"unit": "ms"}, "overrides": []},
             "targets": [{**q, "format": "time_series",
                          "rawSql": "SELECT ts AS time, avg_latency_ms AS \"Latency\" FROM isp_metrics "
                                    "WHERE site_id = '$site' AND $__timeFilter(ts) ORDER BY ts"}]},
        ],
    }


def create_starter(title: str) -> dict:
    res = _request("POST", "/api/dashboards/db", json={"dashboard": starter_dashboard(title), "overwrite": False,
                                                        "message": "Created from the UniFi Monitoring Hub"})
    uid = res.get("uid")
    path = res.get("url") or f"/d/{uid}/{_slug(title)}"
    return {"uid": uid, "title": title, "path": path}
