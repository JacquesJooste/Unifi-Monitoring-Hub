import app.unifi.sync as sync_mod
from fastapi.testclient import TestClient

from app.main import app
from app.unifi.client import UnifiClient

from .fixtures import SITE_ID, transport


def test_connection_discovery_monitoring_and_sync(monkeypatch):
    monkeypatch.setattr(sync_mod, "client_for", lambda conn: UnifiClient("test-key", transport=transport))
    with TestClient(app) as c:
        r = c.post("/api/connections", json={"name": "Client A", "api_key": "test-key"})
        assert r.status_code == 201 and r.json()["discovered"] == {"hosts": 2, "sites": 2}
        assert "api_key" not in str(c.get("/api/connections").json())
        sites = c.get("/api/sites").json()
        assert {s["id"] for s in sites} == {SITE_ID, "site-b"}
        assert c.patch(f"/api/sites/{SITE_ID}", json={"monitored": True}).json()["monitored"] is True
        res = c.post(f"/api/connections/{r.json()['id']}/sync").json()
        assert res["snapshots"] == 1
        site = next(s for s in c.get("/api/sites").json() if s["id"] == SITE_ID)
        assert site["latest"]["wifi_clients"] == 40 and site["host_name"] == "Client A UDM"
        stats = c.get("/api/stats").json()
        assert stats["monitored_sites"] == 1 and stats["devices"] == 2
        assert c.get("/").status_code == 200
        # Webhook alarms carrying only a MAC are enriched from the inventory
        c.post("/api/webhooks/unifi/tok", json={"alarm": {"name": "AP offline", "triggers": [{"device": "AABBCCDDEE02"}]}})
        alarm = c.get("/api/alarms").json()[0]
        assert (alarm["device_name"], alarm["site_id"]) == ("Lobby AP", SITE_ID)


def test_agents_seeded_and_run_endpoint(monkeypatch):
    import app.llm.agent as agent_mod
    from app.llm.base import AgentResult

    class Fake:
        name = "fake"

        def run(self, **kw):
            return AgentResult(text="All good.")

    monkeypatch.setattr(agent_mod, "get_provider", lambda name=None: Fake())
    with TestClient(app) as c:
        agents = c.get("/api/agents").json()
        assert agents[0]["name"] == "Site summariser"
        run = c.post(f"/api/agents/{agents[0]['id']}/run", json={"hours": 24}).json()
        done = c.get(f"/api/runs/{run['id']}").json()
        assert done["status"] == "succeeded" and done["output"] == "All good."
        assert c.post("/api/agents", json={"name": "x", "system_prompt": "y", "tools": ["rm_rf"]}).status_code == 400
