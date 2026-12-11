from fastapi.testclient import TestClient

from app.main import app
from app.webhooks import map_payload

ALARM = {
    "alarm": {
        "name": "Gateway offline",
        "sources": [{"device": "AABBCCDDEE01", "type": "include"}],
        "conditions": [{"condition": {"type": "is", "source": "device_offline"}}],
        "triggers": [{"key": "device_offline", "device": "AABBCCDDEE01", "eventId": "e1", "timestamp": 1765447200000}],
    },
    "timestamp": 1765447200000,
}


def test_map_alarm_manager_payload():
    e = map_payload(ALARM, site_hint="site-a")
    assert e.alarm_name == "Gateway offline"
    assert e.event_key == "device_offline"
    assert e.device_mac == "aa:bb:cc:dd:ee:01"
    assert e.severity == "critical"
    assert e.site_id == "site-a"
    assert e.event_time.year == 2025
    assert e.source == "unifi-alarm-manager"


def test_map_documented_protect_sample():
    # Sample from UniFi's webhook docs, supplied by Jacques (2026-12-11)
    sample = {"alarm": {"name": "test post", "sources": [],
                        "conditions": [{"condition": {"type": "is", "source": "motion"}}],
                        "triggers": [{"key": "motion", "device": "74ACB99F4E24"}]},
              "timestamp": 1722526793954}
    e = map_payload(sample)
    assert (e.alarm_name, e.event_key, e.device_mac, e.severity) == ("test post", "motion", "74:ac:b9:9f:4e:24", "info")
    assert e.event_time.isoformat().startswith("2024-08-01T15:39:53")


def test_map_legacy_event():
    e = map_payload({"key": "EVT_AP_HighRetry", "msg": "AP Lobby has high TX retries", "ap": "aa:bb:cc:dd:ee:02",
                     "site_id": "site-a", "datetime": "2026-12-11T10:00:00Z", "subsystem": "wlan"})
    assert (e.event_key, e.severity, e.site_id, e.device_mac) == ("EVT_AP_HighRetry", "warning", "site-a", "aa:bb:cc:dd:ee:02")
    assert e.source == "wlan"


def test_webhook_endpoint_stores_and_dedupes():
    with TestClient(app) as c:
        assert c.post("/api/webhooks/unifi/wrong", json=ALARM).status_code == 404
        r = c.post("/api/webhooks/unifi/tok?site=site-a", json=ALARM)
        assert r.status_code == 202 and r.json()["duplicate"] is False
        r2 = c.post("/api/webhooks/unifi/tok?site=site-a", json=ALARM)
        assert r2.json()["duplicate"] is True
        alarms = c.get("/api/alarms").json()
        assert len(alarms) == 1 and alarms[0]["severity"] == "critical"
        assert c.get(f"/api/alarms/{alarms[0]['id']}").json()["raw"] == ALARM
        # Non-JSON bodies are kept too
        assert c.post("/api/webhooks/unifi/tok", content=b"plain text alarm").status_code == 202
