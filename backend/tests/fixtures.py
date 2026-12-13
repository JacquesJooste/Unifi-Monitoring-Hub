"""Sample Site Manager API responses, shaped after the published API docs."""
import json

import httpx

HOST_ID = "HOSTA:123"
SITE_ID = "site-a"
SITE_KEY = f"{SITE_ID}@{HOST_ID}"  # hub key for the site

HOSTS_PAGE1 = {"data": [{"id": HOST_ID, "hardwareId": "hw-1", "type": "console", "ipAddress": "203.0.113.10",
                         "reportedState": {"name": "Client A UDM", "hostname": "udm", "version": "4.1.13", "state": "connected"}}],
               "httpStatusCode": 200, "traceId": "t", "nextToken": "page2"}
HOSTS_PAGE2 = {"data": [{"id": "HOSTB:456", "type": "console", "ipAddress": "203.0.113.11",
                         "reportedState": {"hostname": "branch-cloudkey", "state": "disconnected"}}],
               "httpStatusCode": 200, "traceId": "t"}
SITES = {"data": [
    {"siteId": SITE_ID, "hostId": HOST_ID, "meta": {"desc": "Head office", "name": "default", "timezone": "Africa/Johannesburg"},
     "statistics": {"counts": {"totalDevice": 12, "offlineDevice": 1, "pendingUpdateDevice": 2, "wifiClient": 40, "wiredClient": 15,
                               "guestClient": 3, "criticalNotification": 1},
                    "percentages": {"wanUptime": 99.5, "txRetry": 4.2}, "ispInfo": {"name": "Example ISP"}, "internetIssues": []}},
    {"siteId": "site-b", "hostId": "HOSTB:456", "meta": {"desc": "Branch", "name": "default"}, "statistics": {}},
], "httpStatusCode": 200}
DEVICES = {"data": [{"hostId": HOST_ID, "hostName": "Client A UDM", "updatedAt": "2026-12-11T10:00:00Z", "devices": [
    {"id": "dev-1", "mac": "AABBCCDDEE01", "name": "Core switch", "model": "USW-Pro-24", "productLine": "network",
     "status": "online", "version": "7.1.26", "updateAvailable": None, "isConsole": False},
    {"id": "dev-2", "mac": "AABBCCDDEE02", "name": "Lobby AP", "model": "U7-Pro", "productLine": "network",
     "status": "offline", "version": "7.0.50", "updateAvailable": "7.0.66", "isConsole": False},
]}], "httpStatusCode": 200}
ISP = {"data": {"metrics": [{"metricType": "5m", "hostId": HOST_ID, "siteId": SITE_ID, "periods": [
    {"metricTime": "2026-12-11T09:55:00Z", "data": {"wan": {"avgLatency": 12, "maxLatency": 40, "packetLoss": 0, "download_kbps": 50000,
                                                            "upload_kbps": 20000, "uptime": 100, "downtime": 0, "ispName": "Example ISP"}}},
    {"metricTime": "2026-12-11T10:00:00Z", "data": {"wan": {"avgLatency": 85, "maxLatency": 300, "packetLoss": 3.5, "download_kbps": 1000,
                                                            "upload_kbps": 500, "uptime": 90, "downtime": 30, "ispName": "Example ISP"}}},
]}]}, "httpStatusCode": 200}


def handler(request: httpx.Request) -> httpx.Response:
    assert request.headers["X-API-Key"] == "test-key"
    path = request.url.path
    if path == "/v1/hosts":
        return httpx.Response(200, json=HOSTS_PAGE2 if request.url.params.get("nextToken") == "page2" else HOSTS_PAGE1)
    if path == "/v1/sites":
        return httpx.Response(200, json=SITES)
    if path == "/v1/devices":
        return httpx.Response(200, json=DEVICES)
    if path == "/v1/isp-metrics/5m":
        # Same siteId on another console must not be mixed in.
        other = dict(ISP["data"]["metrics"][0], hostId="OTHER:1")
        return httpx.Response(200, json={"data": ISP["data"]["metrics"] + [other], "httpStatusCode": 200})
    return httpx.Response(404, content=json.dumps({"message": "not found"}))


transport = httpx.MockTransport(handler)


ADMIN = ("admin", "test-pass")


def hub_client(auth=ADMIN):
    """A test client signed in as the administrator that HUB_USERNAME/HUB_PASSWORD create."""
    from fastapi.testclient import TestClient

    from app.main import app

    c = TestClient(app)
    if auth:
        c.auth = auth
    return c
