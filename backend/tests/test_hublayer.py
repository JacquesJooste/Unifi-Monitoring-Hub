"""The hub's layer over UniFi data: gateway models, overlays, flags, mutes, alarm rules,
alarm location and Grafana dashboards."""
from datetime import datetime, timedelta, timezone

import app.unifi.sync as sync_mod
from app import grafana
from app.hublayer import alarm_fingerprint, fingerprint
from app.models import AlarmEvent, Connection, IspMetric
from app.monitoring import priority
from app.unifi.client import UnifiClient
from app.webhooks import map_payload, resolve_location

from .fixtures import HOST_ID, SITE_KEY, hub_client, transport

IP_CONFLICT = {
    "app": "network", "name": "Device IP Address Conflict",
    "message": "Two clients are using 192.168.1.20.", "severity": 3,
    "parameters": {"UNIFIcategory": "Monitoring", "UNIFIhost": "Client A UDM",
                   "UNIFIclientMac": "00:11:22:33:44:55", "UNIFIclientIp": "192.168.1.20",
                   "UNIFIconflictMac": "66:77:88:99:aa:bb", "UNIFIutcTime": "2026-12-15T08:00:00Z"},
}


def _setup(c, monkeypatch, monitor=True):
    monkeypatch.setattr(sync_mod, "client_for", lambda conn: UnifiClient("test-key", transport=transport))
    conn = c.post("/api/connections", json={"name": "Client A", "api_key": "test-key"}).json()
    if monitor:
        c.patch(f"/api/sites/{SITE_KEY}", json={"monitored": True})
        c.post(f"/api/connections/{conn['id']}/sync")
    return conn


def _site(c, site_id=SITE_KEY):
    return next(s for s in c.get("/api/sites").json() if s["id"] == site_id)


def test_gateway_model_replaces_the_unifi_site_name(monkeypatch, session):
    with hub_client() as c:
        conn = _setup(c, monkeypatch)
        site = _site(c)
        assert site["display_name"] == "Client A UDM" and site["gateway_model"] is None
        # The console's hardware gives a model until its devices are polled...
        hosts = [{"id": HOST_ID, "reportedState": {"name": "Client A UDM", "hardware": {"name": "UniFi Dream Machine SE"}}}]
        sync_mod.upsert_hosts(session, session.get(Connection, conn["id"]), hosts)
        session.commit()
        assert _site(c)["gateway_model"] == "UniFi Dream Machine SE"
        # ...then the console device's own model ("UDM SE") wins, and keeps winning.
        sync_mod.upsert_devices(session, [{"hostId": HOST_ID, "devices": [
            {"id": "gw", "mac": "AABBCCDDEE99", "name": "Gateway", "model": "UDM SE", "isConsole": True}]}], {})
        session.commit()
        sync_mod.upsert_hosts(session, session.get(Connection, conn["id"]), hosts)
        session.commit()
        assert _site(c)["gateway_model"] == "UDM SE"
        assert next(h for h in c.get("/api/hosts").json() if h["id"] == HOST_ID)["model"] == "UDM SE"
    assert sync_mod.hardware_model({"reportedState": {"hardware": {"shortname": "UCGF"}}}) == "UCGF"
    assert sync_mod.hardware_model({}) is None


def test_site_overlay_rename_describe_flag_and_comments(monkeypatch):
    with hub_client() as c:
        _setup(c, monkeypatch)
        r = c.put(f"/api/sites/{SITE_KEY}/overlay", json={"name": "HQ (Client A)", "description": "Main office, 2 floors"})
        assert r.status_code == 200 and r.json()["overlay"]["name"] == "HQ (Client A)"
        site = _site(c)
        # Source name kept; the hub's name shown.
        assert site["name"] == "Client A UDM" and site["display_name"] == "HQ (Client A)"
        assert site["overlay"]["description"] == "Main office, 2 floors"

        c.put(f"/api/sites/{SITE_KEY}/overlay", json={"flagged": True, "flag_level": "critical", "flag_note": "Customer reports slow Wi-Fi"})
        p = c.get("/api/monitoring/priority").json()
        flag = next(i for i in p["issues"] if i["kind"] == "flag")
        assert flag["title"] == "Customer reports slow Wi-Fi" and flag["level"] == "critical"
        assert flag["site_name"] == "HQ (Client A)" and p["site_levels"][SITE_KEY] == "critical"

        assert c.post(f"/api/sites/{SITE_KEY}/comments", json={"text": "Called the ISP"}).status_code == 201
        assert c.get(f"/api/sites/{SITE_KEY}/comments").json()[0]["author"] == "Administrator"
        assert _site(c)["comment_count"] == 1

        # Clearing everything removes the overlay: the source values show again.
        r = c.put(f"/api/sites/{SITE_KEY}/overlay", json={"name": "", "description": "", "flagged": False})
        assert r.json()["overlay"] is None and _site(c)["display_name"] == "Client A UDM"


def test_viewers_can_flag_and_comment_but_not_rename_or_mute(monkeypatch):
    with hub_client() as admin:
        _setup(admin, monkeypatch)
        viewer = next(r["id"] for r in admin.get("/api/roles").json()["roles"] if r["name"] == "Viewer")
        admin.post("/api/users", json={"username": "vic", "password": "viewer-pass", "role_id": viewer})
    with hub_client(("vic", "viewer-pass")) as c:
        assert c.put(f"/api/sites/{SITE_KEY}/overlay", json={"flagged": True}).status_code == 200
        assert c.put(f"/api/sites/{SITE_KEY}/overlay", json={"name": "Mine"}).status_code == 403
        assert c.post("/api/mutes", json={"fingerprint": f"isp-loss|{SITE_KEY}|", "mode": "permanent"}).status_code == 403
        assert c.put("/api/alarm-rules", json={"match_key": "x"}).status_code == 403


def _isp_loss(session, now, loss=5.0):
    session.add(IspMetric(site_id=SITE_KEY, ts=now - timedelta(minutes=5), packet_loss_pct=loss, avg_latency_ms=20))
    session.commit()


def test_mute_until_clear_hides_a_state_issue_until_it_clears(monkeypatch, session):
    with hub_client() as c:
        _setup(c, monkeypatch)
        now = datetime.now(timezone.utc)
        _isp_loss(session, now)
        p = c.get("/api/monitoring/priority").json()
        loss = next(i for i in p["issues"] if i["fingerprint"] == fingerprint("isp-loss", SITE_KEY))
        r = c.post("/api/mutes", json={"fingerprint": loss["fingerprint"], "mode": "until_clear",
                                       "reason": "Customer accepts the risk", "title": loss["title"], "site_id": SITE_KEY})
        assert r.status_code == 201
        p = c.get("/api/monitoring/priority").json()
        assert loss["fingerprint"] not in {i["fingerprint"] for i in p["issues"]}
        assert p["muted"][0]["mute"]["reason"] == "Customer accepts the risk" and p["counts"]["muted"] == 1

        # The loss clears: the mute goes with it, so the next occurrence shows again.
        session.query(IspMetric).delete()
        session.commit()
        p = c.get("/api/monitoring/priority").json()
        assert p["muted"] == [] and c.get("/api/mutes").json() == []
        _isp_loss(session, now)
        assert any(i["fingerprint"] == loss["fingerprint"] for i in c.get("/api/monitoring/priority").json()["issues"])


def test_permanent_and_timed_mutes(monkeypatch, session):
    with hub_client() as c:
        _setup(c, monkeypatch)
        now = datetime.now(timezone.utc)
        _isp_loss(session, now)
        fp = fingerprint("isp-loss", SITE_KEY)
        c.post("/api/mutes", json={"fingerprint": fp, "mode": "permanent"})
        session.query(IspMetric).delete()
        session.commit()
        c.get("/api/monitoring/priority")
        assert len(c.get("/api/mutes").json()) == 1  # permanent mutes outlive the issue
        _isp_loss(session, now)
        assert fp not in {i["fingerprint"] for i in c.get("/api/monitoring/priority").json()["issues"]}
        mute_id = c.get("/api/mutes").json()[0]["id"]
        assert c.delete(f"/api/mutes/{mute_id}").status_code == 204
        assert fp in {i["fingerprint"] for i in c.get("/api/monitoring/priority").json()["issues"]}

        assert c.post("/api/mutes", json={"fingerprint": fp, "mode": "until"}).status_code == 422
        assert c.post("/api/mutes", json={"fingerprint": fp, "mode": "until", "hours": 4}).status_code == 201
        assert fp not in {i["fingerprint"] for i in c.get("/api/monitoring/priority").json()["issues"]}
        later = priority(session, now + timedelta(hours=5))
        assert later["muted"] == [] and c.get("/api/mutes").json() == []
        assert c.post("/api/mutes", json={"fingerprint": "nonsense", "mode": "permanent"}).status_code == 422


def test_alarm_mute_until_clear_lasts_for_the_episode(monkeypatch, session):
    with hub_client() as c:
        _setup(c, monkeypatch)
        now = datetime.now(timezone.utc)

        def alarm(minutes_ago, n):
            session.add(AlarmEvent(alarm_name="High latency", site_id=SITE_KEY, severity="warning",
                                   received_at=now - timedelta(minutes=minutes_ago), payload_hash=f"h{n}", raw={}))
            session.commit()

        alarm(10, 1)
        fp = alarm_fingerprint(SITE_KEY, "high latency")
        c.post("/api/mutes", json={"fingerprint": fp, "mode": "until_clear"})
        assert fp not in {i["fingerprint"] for i in priority(session, now)["issues"]}
        alarms = c.get("/api/alarms").json()
        assert alarms[0]["muted"] is not None  # the log still has it, marked muted

        # More events in the same episode stay muted...
        alarm(-20, 2)
        assert fp not in {i["fingerprint"] for i in priority(session, now + timedelta(minutes=20))["issues"]}
        # ...a new event after a quiet hour is a new episode and shows.
        alarm(-150, 3)
        shown = priority(session, now + timedelta(minutes=150))
        assert fp in {i["fingerprint"] for i in shown["issues"]} and c.get("/api/mutes").json() == []


def test_mute_an_alarm_type_at_every_site(monkeypatch, session):
    with hub_client() as c:
        _setup(c, monkeypatch)
        now = datetime.now(timezone.utc)
        for n, site in enumerate((SITE_KEY, "site-b@HOSTB:456")):
            session.add(AlarmEvent(alarm_name="Speed test", site_id=site, severity="info", received_at=now, payload_hash=f"s{n}", raw={}))
        session.commit()
        c.post("/api/mutes", json={"fingerprint": "alarm|*|speed test", "mode": "permanent"})
        p = c.get("/api/monitoring/priority").json()
        assert not [i for i in p["issues"] if i["kind"] == "alarm"] and len(p["muted"]) == 2


def test_alarm_rules_rename_reseverity_and_choose_details(monkeypatch):
    with hub_client() as c:
        _setup(c, monkeypatch)
        c.post("/api/webhooks/unifi/tok", json=IP_CONFLICT)
        alarm = c.get("/api/alarms").json()[0]
        assert alarm["display_name"] == "Device IP Address Conflict"
        assert [d["key"] for d in alarm["details"]] == ["site", "message"]
        detail = c.get(f"/api/alarms/{alarm['id']}").json()
        assert "UNIFIclientIp" in detail["params"]

        types = c.get("/api/alarm-types").json()
        t = next(t for t in types["types"] if t["type_key"] == "device ip address conflict")
        assert t["count"] == 1 and "UNIFIconflictMac" in t["params"]

        r = c.put("/api/alarm-rules", json={"match_key": "Device IP Address Conflict", "display_name": "IP conflict",
                                            "severity": "critical", "description": "Find both MACs in the client list.",
                                            "visible_fields": ["site", "param:UNIFIclientIp", "param:UNIFIclientMac"]})
        assert r.status_code == 200
        assert c.put("/api/alarm-rules", json={"match_key": "x", "visible_fields": ["bogus"]}).status_code == 422
        alarm = c.get("/api/alarms").json()[0]
        assert (alarm["display_name"], alarm["display_severity"], alarm["alarm_name"]) == ("IP conflict", "critical", "Device IP Address Conflict")
        assert [(d["label"], d["value"]) for d in alarm["details"]][1:] == [("clientIp", "192.168.1.20"), ("clientMac", "00:11:22:33:44:55")]
        assert alarm["type_description"] == "Find both MACs in the client list."
        p = c.get("/api/monitoring/priority").json()
        assert next(i for i in p["issues"] if i["kind"] == "alarm")["title"] == "IP conflict"

        # Per-alarm overlay beats the rule's name; the source name is kept.
        c.put(f"/api/alarms/{alarm['id']}/overlay", json={"name": "Printer vs laptop", "flagged": True})
        alarm = c.get(f"/api/alarms/{alarm['id']}").json()
        assert alarm["display_name"] == "Printer vs laptop" and alarm["alarm_name"] == "Device IP Address Conflict"
        assert any(i["kind"] == "flag" and i["target"] == f"alarm:{alarm['id']}" for i in c.get("/api/monitoring/priority").json()["issues"])

        rule_id = r.json()["id"]
        assert c.delete(f"/api/alarm-rules/{rule_id}").status_code == 204


def test_ip_conflict_alarm_is_located_by_the_console_named_in_it(monkeypatch, session):
    with hub_client() as c:
        _setup(c, monkeypatch)
        # No ?site=, a client MAC the inventory doesn't know: the console name finds the site.
        c.post("/api/webhooks/unifi/tok", json=IP_CONFLICT)
        alarm = c.get("/api/alarms").json()[0]
        assert alarm["site_id"] == SITE_KEY and alarm["host_id"] == HOST_ID and alarm["site_name"] == "Client A UDM"


def test_alarm_location_fallbacks(monkeypatch, session):
    with hub_client() as c:
        _setup(c, monkeypatch)
    # "default" names every console's first site: ambiguous, so not stored as the site...
    e = resolve_location(session, map_payload({"name": "x", "site_id": "default"}))
    assert e.site_id is None
    # ...unless the console narrows it.
    e = resolve_location(session, map_payload({"name": "x", "site_id": "default"}, host_hint=HOST_ID))
    assert e.site_id == SITE_KEY
    # A MAC anywhere in the parameters that the inventory knows.
    e = resolve_location(session, map_payload({"name": "x", "parameters": {"UNIFIotherMac": "AA:BB:CC:DD:EE:02"}}))
    assert e.site_id == SITE_KEY
    # A site the hub doesn't know (yet) is kept as sent.
    assert resolve_location(session, map_payload({"name": "x"}, site_hint="future-site")).site_id == "future-site"
    # An alarm rule can name the parameter that carries the console.
    from app.models import AlarmRule
    rule = AlarmRule(match_key="x", site_param="Gateway", visible_fields=[])
    e = resolve_location(session, map_payload({"name": "x", "Gateway": "udm"}), rule)
    assert e.site_id == SITE_KEY


def test_relocate_fills_in_alarms_received_before_discovery(monkeypatch):
    with hub_client() as c:
        c.post("/api/webhooks/unifi/tok", json=IP_CONFLICT)
        assert c.get("/api/alarms").json()[0]["site_id"] is None
        _setup(c, monkeypatch, monitor=False)
        assert c.post("/api/alarms/relocate").json() == {"located": 1}
        assert c.get("/api/alarms").json()[0]["site_id"] == SITE_KEY


def test_grafana_dashboards_shown_by_tag_or_pin(monkeypatch):
    monkeypatch.setattr(grafana, "list_dashboards", lambda: [
        {"uid": "a", "title": "Built in Grafana", "path": "/d/a/x", "folder": "General", "tags": [], "tagged": False},
        {"uid": "b", "title": "Tagged hub", "path": "/d/b/y", "folder": "UniFi", "tags": ["hub"], "tagged": True},
    ])
    with hub_client() as c:
        d = {x["uid"]: x for x in c.get("/api/grafana/dashboards").json()["dashboards"]}
        assert (d["a"]["shown"], d["b"]["shown"], d["b"]["shown_because"]) == (False, True, "tag")
        assert c.post("/api/grafana/pins", json={"uid": "a", "title": "Built in Grafana"}).status_code == 201
        d = {x["uid"]: x for x in c.get("/api/grafana/dashboards").json()["dashboards"]}
        assert d["a"]["shown_because"] == "pin"
        assert c.delete("/api/grafana/pins/a").status_code == 204

        c.post("/api/grafana/pins", json={"uid": "a", "title": "Built in Grafana"})

        def down():
            raise grafana.GrafanaError("Grafana isn't reachable")

        monkeypatch.setattr(grafana, "list_dashboards", down)
        res = c.get("/api/grafana/dashboards").json()
        # Pins still list when Grafana is down, so the hub keeps its links.
        assert res["status"]["ok"] is False and [x["uid"] for x in res["dashboards"]] == ["a"]


def test_grafana_starter_dashboard_is_wired_to_the_hub():
    d = grafana.starter_dashboard("Latency review")
    assert d["tags"] == ["hub"] and d["templating"]["list"][0]["query"] == grafana.SITE_VARIABLE_SQL
    assert all(p["datasource"]["uid"] == "hub-postgres" for p in d["panels"])
