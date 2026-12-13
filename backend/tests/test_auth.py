from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import auth
from app.config import get_settings
from app.db import SessionLocal
from app.main import app
from app.models import AppSetting, User, UserSession

from .fixtures import hub_client


def _sign_in(c: TestClient, username="admin", password="test-pass"):
    return c.post("/api/auth/login", json={"username": username, "password": password})


def _role_id(c: TestClient, name: str) -> int:
    return next(r["id"] for r in c.get("/api/roles").json()["roles"] if r["name"] == name)


def test_api_needs_sign_in_but_webhooks_health_and_app_shell_do_not():
    with TestClient(app) as c:
        assert c.get("/api/alarms").status_code == 401
        assert "www-authenticate" not in c.get("/api/alarms").headers  # no browser password prompt
        assert c.get("/docs").status_code == 401
        assert c.get("/api/health").json()["status"] == "ok"
        assert c.post("/api/webhooks/unifi/tok", json={"alarm": {"name": "x"}}).status_code == 202
        assert c.get("/").status_code == 200  # the web app loads, then shows sign-in
        status = c.get("/api/auth/status").json()
        assert status == {"needs_setup": False, "user": None, "min_password": 8}


def test_cookie_sign_in_and_sign_out():
    with TestClient(app) as c:
        assert _sign_in(c, password="wrong").status_code == 401
        r = _sign_in(c)
        assert r.status_code == 200 and r.json()["user"]["role"] == "Administrator"
        assert "httponly" in r.headers["set-cookie"].lower() and "samesite=lax" in r.headers["set-cookie"].lower()
        assert c.get("/api/alarms").status_code == 200
        assert c.get("/api/auth/me").json()["permissions"] == ["admin", "configure", "grafana"]
        assert c.post("/api/auth/logout").status_code == 204
        assert c.get("/api/alarms").status_code == 401


def test_basic_auth_still_works_for_scripts():
    with hub_client() as c:
        assert c.get("/api/alarms").status_code == 200
    with hub_client(auth=("admin", "nope")) as c:
        assert c.get("/api/alarms").status_code == 401


def test_repeated_failures_are_throttled():
    with TestClient(app) as c:
        for _ in range(auth.MAX_FAILURES):
            _sign_in(c, password="wrong")
        assert _sign_in(c).status_code == 429


def test_first_run_setup_only_when_there_are_no_users(monkeypatch, session):
    # Without HUB_PASSWORD, a hub with no users asks whoever opens it to create the administrator.
    session.query(User).delete()
    session.commit()
    monkeypatch.setattr(get_settings(), "hub_password", "")
    with TestClient(app) as c:
        assert c.get("/api/auth/status").json()["needs_setup"] is True
        assert c.post("/api/auth/setup", json={"username": "ops", "password": "short"}).status_code == 422
        r = c.post("/api/auth/setup", json={"username": "ops", "password": "long-enough", "display_name": "Ops"})
        assert r.status_code == 201 and r.json()["user"]["role"] == "Administrator"
        assert c.get("/api/users").status_code == 200  # signed in by setup
        assert c.post("/api/auth/setup", json={"username": "x2", "password": "long-enough"}).status_code == 409


def test_concurrent_first_run_setup_creates_only_one_admin(monkeypatch, session):
    session.query(User).delete()
    session.commit()
    monkeypatch.setattr(get_settings(), "hub_password", "")
    barrier = Barrier(3)

    with TestClient(app) as first, TestClient(app) as second:
        def enroll(client, username):
            barrier.wait()
            return client.post("/api/auth/setup", json={"username": username, "password": "long-enough"})

        with ThreadPoolExecutor(max_workers=2) as pool:
            requests = [
                pool.submit(enroll, first, "ops-one"),
                pool.submit(enroll, second, "ops-two"),
            ]
            barrier.wait()
            responses = [request.result() for request in requests]

    assert sorted(response.status_code for response in responses) == [201, 409]
    assert session.query(User).count() == 1


@pytest.mark.parametrize("second_operation", ["delete", "role_update"])
def test_admin_removals_share_transactional_serialization(second_operation):
    with hub_client() as admin:
        admin_role = _role_id(admin, "Administrator")
        first = next(user for user in admin.get("/api/users").json() if user["username"] == "admin")
        if second_operation == "role_update":
            role = admin.post("/api/roles", json={"name": "Custom admin", "permissions": ["admin"]}).json()
            second = admin.post("/api/users", json={"username": "second-admin", "password": "second-pass",
                                                    "role_id": role["id"]}).json()
        else:
            second = admin.post("/api/users", json={"username": "second-admin", "password": "second-pass",
                                                    "role_id": admin_role}).json()

    first_client = hub_client(auth=("admin", "test-pass"))
    second_client = hub_client(auth=("second-admin", "second-pass"))
    from unittest.mock import patch

    barrier = Barrier(2)

    def synchronized_lock(session):
        barrier.wait(timeout=10)
        auth.lock_admin_state(session)

    def remove_first_admin():
        return second_client.patch(f"/api/users/{first['id']}", json={"is_active": False})

    def remove_second_admin():
        if second_operation == "delete":
            return first_client.delete(f"/api/users/{second['id']}")
        return second_client.put(f"/api/roles/{second['role_id']}", json={
            "name": "Custom admin", "permissions": [],
        })

    with first_client, second_client, patch("app.api.admin.lock_admin_state", synchronized_lock), ThreadPoolExecutor(max_workers=2) as pool:
        first_request = pool.submit(remove_first_admin)
        second_request = pool.submit(remove_second_admin)
        responses = [first_request.result(), second_request.result()]

    statuses = sorted(response.status_code for response in responses)
    if second_operation == "role_update":
        assert statuses == [200, 409]
    else:
        assert statuses in ([200, 409], [204, 409])
    with SessionLocal() as session:
        assert auth.active_admins(session) == 1


def test_admin_password_reset_and_delete_revoke_user_sessions():
    with hub_client() as admin:
        role_id = _role_id(admin, "Viewer")
        user = admin.post("/api/users", json={"username": "reset-target", "password": "original-pass",
                                              "role_id": role_id}).json()
        with TestClient(app) as target:
            assert target.post("/api/auth/login", json={"username": "reset-target",
                                                        "password": "original-pass"}).status_code == 200
            assert target.get("/api/alarms").status_code == 200
            assert _user_session_count(user["id"]) == 1

            assert admin.patch(f"/api/users/{user['id']}", json={"password": "changed-pass"}).status_code == 200
            assert target.get("/api/alarms").status_code == 401
            assert _user_session_count(user["id"]) == 0
            assert target.post("/api/auth/login", json={"username": "reset-target",
                                                        "password": "changed-pass"}).status_code == 200
            assert target.get("/api/alarms").status_code == 200
            assert _user_session_count(user["id"]) == 1

            assert admin.delete(f"/api/users/{user['id']}").status_code == 204
            assert target.get("/api/alarms").status_code == 401
            assert _user_session_count(user["id"]) == 0


def _user_session_count(user_id: int) -> int:
    with SessionLocal() as session:
        return session.query(UserSession).filter(UserSession.user_id == user_id).count()


def test_admin_resetting_own_password_revokes_all_sessions():
    with TestClient(app) as first, TestClient(app) as second:
        assert _sign_in(first).status_code == 200
        assert _sign_in(second).status_code == 200
        user_id = first.get("/api/auth/me").json()["id"]
        assert _user_session_count(user_id) == 2

        assert first.patch(f"/api/users/{user_id}", json={"password": "new-password"}).status_code == 200
        assert _user_session_count(user_id) == 0
        assert first.get("/api/auth/me").status_code == 401
        assert second.get("/api/auth/me").status_code == 401


def test_roles_control_configuration_grafana_and_administration():
    with hub_client() as admin:
        viewer_role = _role_id(admin, "Viewer")
        operator_role = _role_id(admin, "Operator")
        assert admin.post("/api/users", json={"username": "vic", "password": "viewer-pass", "role_id": viewer_role}).status_code == 201
        assert admin.post("/api/users", json={"username": "olive", "password": "operator-pass", "role_id": operator_role}).status_code == 201
        assert admin.post("/api/users", json={"username": "VIC", "password": "viewer-pass", "role_id": viewer_role}).status_code == 409

    with hub_client(auth=("vic", "viewer-pass")) as viewer:
        assert viewer.get("/api/alarms").status_code == 200
        assert viewer.get("/api/sites").status_code == 200
        assert viewer.post("/api/cases", json={"title": "Mine"}).status_code == 201
        assert viewer.get("/api/connections").status_code == 403
        assert viewer.patch("/api/sites/x", json={"monitored": True}).status_code == 403
        assert viewer.get("/api/users").status_code == 403
        assert viewer.get("/api/admin/settings").status_code == 403
        assert viewer.get("/api/config").json()["grafana_url"] == ""

    with hub_client(auth=("olive", "operator-pass")) as operator:
        assert operator.get("/api/connections").status_code == 200
        assert operator.get("/api/config").json()["grafana_url"]
        assert operator.get("/api/users").status_code == 403


def test_custom_roles_and_last_admin_protection(session):
    with hub_client() as c:
        r = c.post("/api/roles", json={"name": "Grafana only", "permissions": ["grafana"]})
        assert r.status_code == 201
        role = r.json()
        assert c.post("/api/roles", json={"name": "x", "permissions": ["root"]}).status_code == 422
        admin_role = _role_id(c, "Administrator")
        assert c.put(f"/api/roles/{admin_role}", json={"name": "Administrator", "permissions": []}).status_code == 409
        assert c.delete(f"/api/roles/{_role_id(c, 'Viewer')}").status_code == 409  # built-in

        me = next(u for u in c.get("/api/users").json() if u["username"] == "admin")
        # The only administrator can't demote, disable or delete themselves out of the hub.
        assert c.patch(f"/api/users/{me['id']}", json={"role_id": role["id"]}).status_code == 409
        assert c.patch(f"/api/users/{me['id']}", json={"is_active": False}).status_code == 409
        assert c.delete(f"/api/users/{me['id']}").status_code == 409

        u = c.post("/api/users", json={"username": "gina", "password": "grafana-pass", "role_id": role["id"]}).json()
        assert c.delete(f"/api/roles/{role['id']}").status_code == 409  # still has a user
        assert c.patch(f"/api/users/{u['id']}", json={"is_active": False}).json()["is_active"] is False
    with hub_client(auth=("gina", "grafana-pass")) as gina:
        assert gina.get("/api/alarms").status_code == 401  # disabled
    with hub_client() as c:
        assert c.delete(f"/api/users/{u['id']}").status_code == 204
        assert c.delete(f"/api/roles/{role['id']}").status_code == 204


def test_change_own_password():
    with TestClient(app) as c:
        _sign_in(c)
        assert c.post("/api/auth/password", json={"current_password": "bad", "new_password": "new-password"}).status_code == 422
        assert c.post("/api/auth/password", json={"current_password": "test-pass", "new_password": "new-password"}).status_code == 204
        assert c.get("/api/alarms").status_code == 200  # this browser stays signed in
    with hub_client(auth=("admin", "new-password")) as c:
        assert c.get("/api/alarms").status_code == 200


def test_alarm_comments_record_their_author():
    with hub_client() as c:
        alarm = c.post("/api/webhooks/unifi/tok", json={"alarm": {"name": "AP offline"}}).json()
        c.post(f"/api/alarms/{alarm['id']}/comments", json={"text": "Looking into it"})
        assert c.get(f"/api/alarms/{alarm['id']}/comments").json()[0]["author"] == "Administrator"


def test_hub_settings_override_env_take_effect_and_reset(session):
    with hub_client() as c:
        data = c.get("/api/admin/settings").json()
        by_key = {s["key"]: s for s in data["settings"]}
        assert by_key["poll_interval_seconds"]["value"] == 300 and by_key["poll_interval_seconds"]["source"] == "default"
        assert "value" not in by_key["anthropic_api_key"]  # secrets never leave the server
        assert by_key["hub_port"]["readonly"] is True

        r = c.put("/api/admin/settings", json={"values": {"poll_interval_seconds": 120, "anthropic_api_key": "sk-test",
                                                          "anthropic_model": "claude-sonnet-5-5"}})
        assert r.status_code == 200 and set(r.json()["changed"]) == {"poll_interval_seconds", "anthropic_api_key", "anthropic_model"}
        assert get_settings().poll_interval_seconds == 120 and get_settings().anthropic_api_key == "sk-test"
        stored = session.get(AppSetting, "anthropic_api_key")
        assert stored.value != "sk-test" and stored.updated_by == "admin"  # encrypted at rest
        assert c.get("/api/config").json()["providers"]["anthropic"]["configured"] is True

        for bad in ({"poll_interval_seconds": 5}, {"unifi_api_base": "ftp://x"}, {"default_llm_provider": "x"},
                    {"webhook_token": "short"}, {"hub_port": 9000}, {"nope": 1}):
            assert c.put("/api/admin/settings", json={"values": bad}).status_code == 422, bad

        c.put("/api/admin/settings", json={"reset": ["poll_interval_seconds", "anthropic_api_key"]})
        assert get_settings().poll_interval_seconds == 300 and get_settings().anthropic_api_key == ""
        assert session.scalars(select(AppSetting).where(AppSetting.key == "poll_interval_seconds")).first() is None


def test_saved_settings_are_applied_at_startup(session):
    with hub_client() as c:
        c.put("/api/admin/settings", json={"values": {"retention_days": 30, "openai_api_key": "sk-o"}})
    # Simulate a restart: the process starts from the .env values again.
    get_settings().retention_days, get_settings().openai_api_key = 365, ""
    with hub_client() as c:
        assert get_settings().retention_days == 30 and get_settings().openai_api_key == "sk-o"


def test_poll_interval_change_reschedules_the_poller(monkeypatch):
    from apscheduler.schedulers.background import BackgroundScheduler

    from app.main import _reschedule

    scheduler = BackgroundScheduler(timezone="UTC")
    scheduler.add_job(lambda: None, "interval", seconds=300, id="unifi-sync")
    scheduler.start(paused=True)
    try:
        get_settings().poll_interval_seconds = 90
        _reschedule(scheduler)({"poll_interval_seconds"})
        assert scheduler.get_job("unifi-sync").trigger.interval.total_seconds() == 90
    finally:
        scheduler.shutdown(wait=False)
