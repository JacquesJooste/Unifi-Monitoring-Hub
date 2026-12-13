from datetime import datetime, timedelta, timezone

import pytest

from app.dashboards.query import QuerySpec, WidgetQuery, compile_expression, run_widget
from app.dashboards.templates import TEMPLATES
from app.main import app  # noqa: F401
from app.models import AlarmEvent, Connection, Device, Host, IspMetric, Site, SiteSnapshot
from app.monitoring import priority

from .fixtures import hub_client

NOW = datetime.now(timezone.utc)


@pytest.fixture
def estate(session):
    session.add(Connection(id=1, name="Acct", api_key_encrypted="x"))
    session.flush()
    session.add_all([
        Host(id="H1", connection_id=1, name="HQ console", is_online=True),
        Site(id="a@H1", unifi_site_id="a", host_id="H1", connection_id=1, name="Head office", monitored=True),
        Site(id="b@H2", unifi_site_id="b", host_id="H2", connection_id=1, name="Branch", monitored=True),
        Device(id="d1", host_id="H1", site_id="a@H1", name="Lobby AP", model="U7-Pro", status="offline"),
        Device(id="d2", host_id="H1", site_id="a@H1", name="Core", model="USW-24", status="online"),
    ])
    for i in range(6):
        ts = NOW - timedelta(minutes=10 * i)
        session.add(SiteSnapshot(site_id="a@H1", ts=ts, wifi_clients=10 + i, wired_clients=5, offline_devices=1, wan_uptime_pct=100))
        session.add(SiteSnapshot(site_id="b@H2", ts=ts, wifi_clients=20, wired_clients=0, offline_devices=0, wan_uptime_pct=100))
        session.add(IspMetric(site_id="b@H2", ts=ts, avg_latency_ms=150, packet_loss_pct=0.5))
    for i, sev in enumerate(["critical", "critical", "warning", "info"]):
        session.add(AlarmEvent(alarm_name="Gateway down" if sev == "critical" else f"Alarm {i}", severity=sev, site_id="a@H1",
                               received_at=NOW - timedelta(minutes=5 + i), payload_hash=f"h{i}", raw={}, device_name="Gateway"))
    session.commit()
    return session


def q(**kw):
    return WidgetQuery(queries={"A": QuerySpec(**kw)})


def test_value_category_and_timeseries_queries(estate):
    assert run_widget(estate, q(source="alarms", metric="count", agg="count"))["value"] == 4
    cats = run_widget(estate, q(source="alarms", group_by="severity"))
    assert {r["key"]: r["value"] for r in cats["rows"]} == {"critical": 2, "warning": 1, "info": 1}
    ts = run_widget(estate, q(source="site_health", metric="wifi_clients", agg="avg", group_by="time", split_by="site_id", bucket="1h"))
    assert ts["kind"] == "timeseries" and {s["name"] for s in ts["series"]} == {"Head office", "Branch"}
    by_model = run_widget(estate, q(source="devices", group_by="model"))
    assert len(by_model["rows"]) == 2


def test_latest_value_and_calculated_widgets(estate):
    clients = WidgetQuery(queries={"A": QuerySpec(source="site_health", metric="wifi_clients", agg="last"),
                                   "B": QuerySpec(source="site_health", metric="wired_clients", agg="last")}, expression="A + B")
    assert run_widget(estate, clients)["value"] == 10 + 5 + 20
    per_site = run_widget(estate, q(source="site_health", metric="wifi_clients", agg="last", group_by="site_id"))
    assert {r["key"]: r["value"] for r in per_site["rows"]} == {"Head office": 10, "Branch": 20}
    ratio = WidgetQuery(queries={"A": QuerySpec(source="alarms", filters={"severity": "critical"}),
                                 "B": QuerySpec(source="alarms")}, expression="A / B * 100")
    assert run_widget(estate, ratio)["value"] == 50


def test_expressions_are_restricted():
    f = compile_expression("(A - B) / 2", {"A", "B"})
    assert f({"A": 10, "B": 4}) == 3 and f({"A": 1, "B": None}) is None
    assert compile_expression("A / B", {"A", "B"})({"A": 1, "B": 0}) is None
    for bad in ["__import__('os')", "A ** 2", "C + 1", "A.real", "[A]"]:
        with pytest.raises(ValueError):
            compile_expression(bad, {"A", "B"})


def test_invalid_specs_are_rejected(estate):
    for spec in [dict(source="alarms", group_by="password"), dict(source="isp", metric="api_key", agg="avg"),
                 dict(source="devices", group_by="time"), dict(source="alarms", filters={"raw": "x"})]:
        with pytest.raises(ValueError):
            run_widget(estate, q(**spec))


def test_every_template_widget_runs(estate):
    for t in TEMPLATES.values():
        for w in t["widgets"]:
            result = run_widget(estate, WidgetQuery(**w["query"]))
            assert result["kind"] in ("value", "categories", "timeseries"), w["id"]


def test_dashboard_api_templates_are_read_only():
    with hub_client() as c:
        listed = c.get("/api/dashboards").json()
        assert {d["template_key"] for d in listed} >= set(TEMPLATES)
        tmpl = c.get(f"/api/dashboards/{listed[0]['id']}").json()
        assert c.delete(f"/api/dashboards/{tmpl['id']}").status_code == 409
        copy = c.post("/api/dashboards", json={"name": "Mine", "widgets": tmpl["widgets"]})
        assert copy.status_code == 201
        d = copy.json()
        d["widgets"] = d["widgets"][:1]
        assert len(c.put(f"/api/dashboards/{d['id']}", json=d).json()["widgets"]) == 1
        assert c.delete(f"/api/dashboards/{d['id']}").status_code == 204
        bad = c.post("/api/dashboards/query", json={"queries": {"A": {"source": "alarms", "group_by": "nope"}}})
        assert bad.status_code == 422
        assert "sources" in c.get("/api/dashboards/catalogue").json()


def test_priority_orders_critical_first(estate):
    p = priority(estate, now=NOW)
    assert p["overall"] == "critical"
    first = p["issues"][0]
    assert first["level"] == "critical"
    kinds = [(i["kind"], i["site_name"]) for i in p["issues"]]
    assert ("offline", "Head office") in kinds and ("isp", "Branch") in kinds
    burst = next(i for i in p["issues"] if i["kind"] == "alarm" and i["title"] == "Gateway down")
    assert burst["count"] == 2 and burst["level"] == "critical"
    offline = next(i for i in p["issues"] if i["kind"] == "offline")
    assert "Lobby AP" in offline["detail"]
    assert p["site_levels"] == {"a@H1": "critical", "b@H2": "warning"}
    assert p["sites"] == {"total": 2, "critical": 1, "warning": 1, "ok": 0}
