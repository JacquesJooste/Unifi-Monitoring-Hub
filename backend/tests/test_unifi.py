from sqlalchemy import select

from app.models import Connection, Device, Host, IspMetric, Site, SiteSnapshot
from app.security import encrypt
from app.unifi.client import UnifiApiError, UnifiClient
from app.unifi.sync import sync_connection

from .fixtures import HOST_ID, SITE_ID, SITE_KEY, transport


def client():
    return UnifiClient("test-key", "https://api.ui.com", transport=transport)


def test_discover_pages_and_groups_sites():
    d = client().discover()
    assert [h["id"] for h in d["hosts"]] == [HOST_ID, "HOSTB:456"]
    assert d["hosts"][0]["name"] == "Client A UDM"
    assert d["hosts"][0]["sites"] == [{"siteId": SITE_ID, "name": "Client A UDM", "unifiName": "Head office"}]
    assert d["hosts"][1]["name"] == "branch-cloudkey"


def test_api_error_raised():
    try:
        client()._request("GET", "/v1/nope")
    except UnifiApiError as exc:
        assert exc.status == 404
    else:
        raise AssertionError("expected error")


def test_sync_only_polls_monitored_sites(session):
    conn = Connection(name="t", api_key_encrypted=encrypt("test-key"))
    session.add(conn)
    session.commit()

    first = sync_connection(session, conn, client())
    assert first["sites"] == 2 and first["snapshots"] == 0 and first["devices"] == 0

    session.get(Site, SITE_KEY).monitored = True
    session.commit()
    res = sync_connection(session, conn, client())
    assert res["snapshots"] == 1 and res["devices"] == 2 and res["isp_metrics"] == 2 and not res["errors"]

    snap = session.scalars(select(SiteSnapshot)).one()
    assert (snap.total_devices, snap.offline_devices, snap.wifi_clients, snap.wan_uptime_pct) == (12, 1, 40, 99.5)
    assert session.get(Device, "dev-2").site_id == SITE_KEY
    assert session.get(Host, HOST_ID).is_online is True
    assert session.get(Site, SITE_KEY).monitored is True  # preserved across re-sync

    again = sync_connection(session, conn, client())
    assert again["isp_metrics"] == 0  # no duplicate samples
    assert len(session.scalars(select(IspMetric)).all()) == 2


def test_sites_are_named_after_their_console():
    from app.unifi.client import site_label

    default = {"siteId": "a", "meta": {"name": "default", "desc": "Default"}}
    other = {"siteId": "b", "meta": {"name": "x1y2", "desc": "Guest block"}}
    assert site_label(default, "Riverside UDM", 1) == "Riverside UDM"
    assert site_label(other, "Riverside UDM", 1) == "Riverside UDM"
    # Several sites on one console: the built-in site keeps the console name, others add theirs.
    assert site_label(default, "Riverside UDM", 2) == "Riverside UDM"
    assert site_label(other, "Riverside UDM", 2) == "Riverside UDM · Guest block"
    assert site_label(default, None, 1) == "Default"


def test_synced_site_takes_console_name(session):
    conn = Connection(name="t", api_key_encrypted=encrypt("test-key"))
    session.add(conn)
    session.commit()
    sync_connection(session, conn, client())
    site = session.get(Site, SITE_KEY)
    assert (site.name, site.description) == ("Client A UDM", "Head office")
    assert session.get(Site, "site-b@HOSTB:456").name == "branch-cloudkey"
