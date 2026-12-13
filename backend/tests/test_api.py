from uuid import uuid4

import app.unifi.sync as sync_mod
import pytest
from sqlalchemy.orm import Session

from app.main import app
from app.db import SessionLocal
from app.models import InvestigationCase
from app.unifi.client import UnifiClient

from .fixtures import SITE_KEY, transport, hub_client


def test_connection_discovery_monitoring_and_sync(monkeypatch):
    monkeypatch.setattr(sync_mod, "client_for", lambda conn: UnifiClient("test-key", transport=transport))
    with hub_client() as c:
        r = c.post("/api/connections", json={"name": "Client A", "api_key": "test-key"})
        assert r.status_code == 201 and r.json()["discovered"] == {"hosts": 2, "sites": 2}
        assert "api_key" not in str(c.get("/api/connections").json())
        sites = c.get("/api/sites").json()
        assert {s["id"] for s in sites} == {SITE_KEY, "site-b@HOSTB:456"}
        assert c.patch(f"/api/sites/{SITE_KEY}", json={"monitored": True}).json()["monitored"] is True
        res = c.post(f"/api/connections/{r.json()['id']}/sync").json()
        assert res["snapshots"] == 1
        site = next(s for s in c.get("/api/sites").json() if s["id"] == SITE_KEY)
        assert site["latest"]["wifi_clients"] == 40 and site["host_name"] == "Client A UDM"
        stats = c.get("/api/stats").json()
        assert stats["monitored_sites"] == 1 and stats["devices"] == 2
        assert c.get("/").status_code == 200
        # Webhook alarms carrying only a MAC are enriched from the inventory
        c.post("/api/webhooks/unifi/tok", json={"alarm": {"name": "AP offline", "triggers": [{"device": "AABBCCDDEE02"}]}})
        alarm = c.get("/api/alarms").json()[0]
        assert (alarm["device_name"], alarm["site_id"]) == ("Lobby AP", SITE_KEY)
        # A plain UniFi siteId in ?site= resolves to the hub's site key
        c.post("/api/webhooks/unifi/tok?site=site-a", json={"alarm": {"name": "Motion", "triggers": [{"key": "motion"}]}, "timestamp": 1})
        assert c.get("/api/alarms").json()[0]["site_id"] == SITE_KEY


def test_agents_seeded_and_run_endpoint(monkeypatch):
    import app.llm.agent as agent_mod
    from app.llm.base import AgentResult

    calls = []

    class Fake:
        name = "fake"

        def run(self, **kw):
            calls.append(kw)
            return AgentResult(text="All good.")

    monkeypatch.setattr(agent_mod, "get_provider", lambda name=None: Fake())
    with hub_client() as c:
        agents = c.get("/api/agents").json()
        assert agents[0]["name"] == "Site summariser"
        run = c.post(f"/api/agents/{agents[0]['id']}/run", json={"hours": 24}).json()
        done = c.get(f"/api/runs/{run['id']}").json()
        assert done["status"] == "succeeded" and done["output"] == "All good."
        chat = c.post(f"/api/agents/{agents[0]['id']}/run", json={
            "start": "2026-12-01T00:00:00Z", "end": "2026-12-02T00:00:00Z",
            "prompt": "What happened?", "chat": True,
        }).json()
        done = c.get(f"/api/runs/{chat['id']}").json()
        assert done["status"] == "succeeded" and done["prompt"] == "What happened?"
        assert done["window_start"].startswith("2026-12-01")
        assert calls[-1]["prompt"] == "What happened?"
        assert "answer the user's questions directly" in calls[-1]["system"]
        assert c.post("/api/agents", json={"name": "x", "system_prompt": "y", "tools": ["rm_rf"]}).status_code == 400


def test_case_snapshots_and_revision_conflicts():
    with hub_client() as c:
        body = {"title": "ISP investigation", "labels": "network", "blocks": [
            {"kind": "evidence", "title": "Alarm", "group": "Site A", "content": '{"message":"offline"}'},
            {"kind": "text", "title": "Notes", "group": "", "content": "Please investigate."},
        ]}
        created = c.post("/api/cases", json=body)
        assert created.status_code == 201
        case = created.json()
        stored = c.get(f"/api/cases/{case['id']}").json()
        assert [{k: b[k] for k in ("kind", "title", "group", "content")} for b in stored["blocks"]] == body["blocks"]
        assert stored["created_by"] == "Administrator" and stored["summary"] == ""
        assert c.get("/api/cases").json()[0]["id"] == case["id"]
        updated = c.put(f"/api/cases/{case['id']}", json={**body, "revision": 1, "title": "Updated"})
        assert updated.status_code == 200 and updated.json()["revision"] == 2
        assert c.put(f"/api/cases/{case['id']}", json={**body, "revision": 1}).status_code == 409
        assert c.get(f"/api/cases/{case['id']}").json()["title"] == "Updated"
        assert c.put("/api/cases/999", json={**body, "revision": 1}).status_code == 404
        assert c.post("/api/cases", json={"title": " "}).status_code == 422
        assert c.post("/api/cases", json={"title": "Case", "blocks": [{"kind": "invalid"}]}).status_code == 422


def test_case_delete():
    with hub_client() as c:
        case = c.post("/api/cases", json={"title": "Old case"}).json()
        assert c.delete(f"/api/cases/{case['id']}").status_code == 204
        assert c.get(f"/api/cases/{case['id']}").status_code == 404
        assert c.get("/api/cases").json() == []
        assert c.delete(f"/api/cases/{case['id']}").status_code == 404


def test_alarm_comments_are_local_and_persistent():
    with hub_client() as c:
        alarm_id = c.post("/api/webhooks/unifi/tok", json={"name": "Test"}).json()["id"]
        assert c.post(f"/api/alarms/{alarm_id}/comments", json={"text": "  Investigating  "}).status_code == 201
        assert c.get(f"/api/alarms/{alarm_id}/comments").json()[0]["text"] == "Investigating"
        assert c.post(f"/api/alarms/{alarm_id}/comments", json={"text": " "}).status_code == 422
        assert c.get("/api/alarms/999/comments").status_code == 404
        assert c.post("/api/alarms/999/comments", json={"text": "No alarm"}).status_code == 404


def test_add_evidence_appends_on_the_server():
    with hub_client() as c:
        case = c.post("/api/cases", json={"title": "Outage", "summary": "Why did the lobby AP drop?"}).json()
        r = c.post(f"/api/cases/{case['id']}/evidence",
                   json={"source": "alarm", "title": "Alarm: AP offline", "group": "Riverside", "data": {"alarm": {"id": 1}}})
        assert r.status_code == 201 and r.json()["revision"] == 2
        first_block = c.get(f"/api/cases/{case['id']}").json()["blocks"][0]
        assert first_block["source"] == "alarm" and first_block["added_by"] == "Administrator" and first_block["added_at"]
        assert first_block["id"]
        second = c.post(f"/api/cases/{case['id']}/evidence",
                        json={"source": "site", "title": "Site snapshot", "data": {"site": {"id": "a"}}})
        assert second.status_code == 201 and second.json()["revision"] == 3
        blocks = c.get(f"/api/cases/{case['id']}").json()["blocks"]
        assert len(blocks) == 2 and blocks[0]["id"] == first_block["id"] and blocks[1]["id"] != first_block["id"]
        # An editor holding the old revision now gets a conflict instead of silently dropping the evidence.
        assert c.put(f"/api/cases/{case['id']}", json={"title": "x", "revision": 1}).status_code == 409
        bad = c.post(f"/api/cases/{case['id']}/evidence", json={"source": "nope", "data": {}})
        assert bad.status_code == 422


def test_legacy_case_block_ids_are_persisted_and_stable():
    with hub_client() as c:
        case = c.post("/api/cases", json={
            "title": "Legacy case",
            "blocks": [{"kind": "text", "title": "Notes", "content": "Existing"}],
        }).json()
        with SessionLocal() as session:
            row = session.get(InvestigationCase, case["id"])
            row.blocks = [{key: value for key, value in row.blocks[0].items() if key != "id"}]
            session.commit()

        loaded = c.get(f"/api/cases/{case['id']}").json()
        block_id = loaded["blocks"][0]["id"]
        assert loaded["revision"] == case["revision"] + 1
        assert c.get(f"/api/cases/{case['id']}").json()["blocks"][0]["id"] == block_id
        appended = c.post(f"/api/cases/{case['id']}/evidence", json={
            "source": "site", "title": "Snapshot", "data": {"site": {"id": "a"}},
        })
        assert appended.status_code == 201 and appended.json()["revision"] == loaded["revision"] + 1
        blocks = c.get(f"/api/cases/{case['id']}").json()["blocks"]
        assert blocks[0]["id"] == block_id and blocks[1]["id"] != block_id


@pytest.mark.parametrize("race_kind", ["evidence", "editor"])
def test_add_evidence_retries_after_concurrent_case_update(monkeypatch, race_kind):
    with hub_client() as c:
        case = c.post("/api/cases", json={
            "title": "Outage",
            "summary": "Initial summary",
            "blocks": [{"kind": "text", "title": "Notes", "content": "Initial notes"}],
        }).json()
        original_execute = Session.execute
        interleaved = False

        def execute_with_interleaving(session, statement, *args, **kwargs):
            nonlocal interleaved
            target_table = getattr(statement, "table", None)
            if not interleaved and getattr(target_table, "name", None) == InvestigationCase.__tablename__:
                interleaved = True
                # Let a competing transaction commit after the append read but before its CAS update.
                session.rollback()
                with SessionLocal() as concurrent:
                    row = concurrent.get(InvestigationCase, case["id"])
                    if race_kind == "evidence":
                        row.blocks = [*row.blocks, {
                            "id": str(uuid4()), "kind": "evidence", "source": "site",
                            "title": "Concurrent evidence", "group": "", "content": "{}",
                            "note": "", "added_by": "Administrator", "added_at": "2026-12-13T00:00:00",
                        }]
                    else:
                        row.title = "Edited concurrently"
                        row.summary = "Concurrent summary"
                    row.revision += 1
                    concurrent.commit()
            return original_execute(session, statement, *args, **kwargs)

        monkeypatch.setattr(Session, "execute", execute_with_interleaving)
        response = c.post(f"/api/cases/{case['id']}/evidence", json={
            "source": "alarm", "title": "Appended evidence", "data": {"alarm": {"id": 1}},
        })
        assert interleaved and response.status_code == 201
        assert response.json()["revision"] == case["revision"] + 2
        saved = c.get(f"/api/cases/{case['id']}").json()
        assert saved["revision"] == response.json()["revision"]
        if race_kind == "evidence":
            assert [block["title"] for block in saved["blocks"]] == [
                "Notes", "Concurrent evidence", "Appended evidence",
            ]
        else:
            assert saved["title"] == "Edited concurrently"
            assert saved["summary"] == "Concurrent summary"
            assert [block["title"] for block in saved["blocks"]] == ["Notes", "Appended evidence"]
