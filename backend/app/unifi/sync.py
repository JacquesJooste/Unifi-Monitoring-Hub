"""Pull data from the Site Manager API into the hub's tables."""
from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Connection, Device, Host, IspMetric, Site, SiteSnapshot, utcnow
from ..security import decrypt
from .client import UnifiClient, hardware_model, host_display_name, site_display_name, site_label

log = logging.getLogger(__name__)


def parse_ts(value: Any) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        # Accept seconds or milliseconds since epoch.
        seconds = value / 1000 if value > 1e11 else value
        return datetime.fromtimestamp(seconds, tz=timezone.utc)
    if isinstance(value, str):
        try:
            dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    return None


def norm_mac(mac: Any) -> str | None:
    """Normalise a MAC to lower-case colon form so webhooks and inventory join up."""
    if not isinstance(mac, str) or not mac:
        return None
    hexchars = re.sub(r"[^0-9a-fA-F]", "", mac)
    if len(hexchars) != 12:
        return mac.lower()
    return ":".join(hexchars[i : i + 2] for i in range(0, 12, 2)).lower()


def site_key(host_id: str | None, site_id: str) -> str:
    """Hub-wide site key. UniFi site IDs are only unique within one console."""
    return f"{site_id}@{host_id}" if host_id else site_id


def _num(value: Any) -> float | None:
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _first_present(d: dict, *keys: str) -> Any:
    for k in keys:
        if d.get(k) is not None:
            return d[k]
    return None


def _int(value: Any) -> int | None:
    f = _num(value)
    return int(f) if f is not None else None


def client_for(conn: Connection) -> UnifiClient:
    return UnifiClient(decrypt(conn.api_key_encrypted), conn.base_url)


# -- upserts ---------------------------------------------------------------
def upsert_hosts(session: Session, conn: Connection, hosts: list[dict]) -> None:
    for h in hosts:
        rs = h.get("reportedState") or {}
        row = session.get(Host, h["id"]) or Host(id=h["id"], connection_id=conn.id)
        row.connection_id = conn.id
        row.name = host_display_name(h)
        row.hardware_id = h.get("hardwareId")
        row.type = h.get("type")
        row.ip_address = h.get("ipAddress")
        firmware = rs.get("firmware") if isinstance(rs.get("firmware"), dict) else {}
        row.firmware_version = rs.get("version") or firmware.get("version")
        state = rs.get("state")
        row.is_online = (state == "connected") if state else None
        console = session.scalars(
            select(Device.model).where(Device.host_id == h["id"], Device.is_console.is_(True), Device.model.is_not(None))
        ).first()
        row.model = console or hardware_model(h) or row.model
        row.last_seen_at = utcnow()
        row.raw = h
        session.add(row)


def upsert_sites(session: Session, conn: Connection, sites: list[dict]) -> list[Site]:
    """Upsert sites. Run after ``upsert_hosts``: sites are named after their console."""
    rows = []
    per_console: dict[str | None, int] = {}
    for s in sites:
        per_console[s.get("hostId")] = per_console.get(s.get("hostId"), 0) + 1
    for s in sites:
        meta = s.get("meta") or {}
        key = site_key(s.get("hostId"), s["siteId"])
        row = session.get(Site, key) or Site(id=key, connection_id=conn.id, monitored=False)
        row.unifi_site_id = s["siteId"]
        row.connection_id = conn.id
        row.host_id = s.get("hostId")
        host = session.get(Host, s.get("hostId")) if s.get("hostId") else None
        row.name = site_label(s, host.name if host else None, per_console.get(s.get("hostId"), 1))
        # The name UniFi itself uses for the site (often just "Default").
        row.description = site_display_name(s)
        row.timezone = meta.get("timezone")
        row.last_seen_at = utcnow()
        row.raw = s
        session.add(row)
        rows.append(row)
    return rows


def snapshot_from_site(s: dict) -> SiteSnapshot:
    stats = s.get("statistics") or {}
    counts = stats.get("counts") or {}
    pct = stats.get("percentages") or {}
    isp = stats.get("ispInfo") or {}
    return SiteSnapshot(
        site_id=site_key(s.get("hostId"), s["siteId"]),
        host_id=s.get("hostId"),
        ts=utcnow(),
        total_devices=_int(counts.get("totalDevice")),
        offline_devices=_int(counts.get("offlineDevice")),
        pending_update_devices=_int(counts.get("pendingUpdateDevice")),
        wifi_clients=_int(counts.get("wifiClient")),
        wired_clients=_int(counts.get("wiredClient")),
        guest_clients=_int(counts.get("guestClient")),
        critical_notifications=_int(counts.get("criticalNotification")),
        wan_uptime_pct=_num(pct.get("wanUptime")),
        tx_retry_pct=_num(pct.get("txRetry")),
        isp_name=isp.get("name") or isp.get("organization"),
        raw=stats,
    )


def upsert_devices(session: Session, device_groups: list[dict], site_by_host: dict[str, str | None]) -> int:
    n = 0
    for group in device_groups:
        host_id = group.get("hostId")
        for d in group.get("devices") or []:
            dev_id = d.get("id") or d.get("mac")
            if not dev_id:
                continue
            row = session.get(Device, dev_id) or Device(id=dev_id, host_id=host_id)
            row.host_id = host_id
            row.site_id = site_by_host.get(host_id)
            row.mac = norm_mac(d.get("mac"))
            row.name = d.get("name")
            row.model = d.get("model") or d.get("shortname")
            row.product_line = d.get("productLine")
            row.ip = d.get("ip")
            row.status = d.get("status")
            row.version = d.get("version")
            row.firmware_status = d.get("firmwareStatus")
            row.update_available = d.get("updateAvailable")
            row.is_console = d.get("isConsole")
            row.updated_at = parse_ts(group.get("updatedAt")) or utcnow()
            row.raw = d
            session.add(row)
            n += 1
            if row.is_console and row.model and host_id and (host := session.get(Host, host_id)):
                host.model = row.model
    return n


def store_isp_metrics(session: Session, metric_sets: list[dict], site_keys: set[str], interval: str = "5m") -> int:
    n = 0
    for m in metric_sets:
        if not m.get("siteId"):
            continue
        site_id = site_key(m.get("hostId"), m["siteId"])
        if site_id not in site_keys:
            continue
        existing = set(
            session.scalars(select(IspMetric.ts).where(IspMetric.site_id == site_id, IspMetric.interval == interval))
        )
        existing = {e if e.tzinfo else e.replace(tzinfo=timezone.utc) for e in existing}
        for p in m.get("periods") or []:
            ts = parse_ts(p.get("metricTime"))
            if ts is None or ts in existing:
                continue
            wan = (p.get("data") or {}).get("wan") or {}
            session.add(
                IspMetric(
                    site_id=site_id,
                    host_id=m.get("hostId"),
                    ts=ts,
                    interval=interval,
                    avg_latency_ms=_num(wan.get("avgLatency")),
                    max_latency_ms=_num(wan.get("maxLatency")),
                    packet_loss_pct=_num(_first_present(wan, "packetLoss", "packetLossRate")),
                    download_kbps=_num(wan.get("download_kbps")),
                    upload_kbps=_num(wan.get("upload_kbps")),
                    uptime_pct=_num(wan.get("uptime")),
                    downtime_s=_num(wan.get("downtime")),
                    isp_name=wan.get("ispName"),
                    raw=p,
                )
            )
            existing.add(ts)
            n += 1
    return n


# -- orchestration ---------------------------------------------------------
def discover_connection(session: Session, conn: Connection, client: UnifiClient | None = None) -> dict:
    """Refresh the host and site catalogue for a connection (no time series)."""
    own = client is None
    client = client or client_for(conn)
    try:
        hosts = client.list_hosts()
        sites = client.list_sites()
        upsert_hosts(session, conn, hosts)
        upsert_sites(session, conn, sites)
        conn.last_error = None
        session.commit()
        return {"hosts": len(hosts), "sites": len(sites)}
    finally:
        if own:
            client.close()


def sync_connection(session: Session, conn: Connection, client: UnifiClient | None = None) -> dict:
    """Full poll: catalogue, plus snapshots, devices and ISP metrics for monitored sites."""
    own = client is None
    client = client or client_for(conn)
    result = {"hosts": 0, "sites": 0, "snapshots": 0, "devices": 0, "isp_metrics": 0, "errors": []}
    try:
        hosts = client.list_hosts()
        sites = client.list_sites()
        upsert_hosts(session, conn, hosts)
        site_rows = upsert_sites(session, conn, sites)
        session.flush()
        result["hosts"], result["sites"] = len(hosts), len(sites)

        monitored = {r.id for r in site_rows if r.monitored}
        for s in sites:
            if site_key(s.get("hostId"), s["siteId"]) in monitored:
                session.add(snapshot_from_site(s))
                result["snapshots"] += 1

        monitored_hosts = sorted({r.host_id for r in site_rows if r.monitored and r.host_id})
        if monitored_hosts:
            sites_per_host: dict[str, list[str]] = {}
            for r in site_rows:
                sites_per_host.setdefault(r.host_id, []).append(r.id)
            # Devices are reported per host. Attach them to a site only when it is unambiguous.
            site_by_host = {h: (ids[0] if len(ids) == 1 else None) for h, ids in sites_per_host.items()}
            try:
                groups = client.list_devices(monitored_hosts)
                result["devices"] = upsert_devices(session, groups, site_by_host)
            except Exception as exc:  # keep polling other data
                log.warning("device sync failed: %s", exc)
                result["errors"].append(f"devices: {exc}")

            try:
                # The GET returns every site the key can see in one call. (The POST /query
                # variant returned no data for a valid site in live testing, 2026-12-11.)
                metrics = client.isp_metrics("5m", "24h")
                result["isp_metrics"] = store_isp_metrics(session, metrics, monitored)
            except Exception as exc:
                log.warning("ISP metrics sync failed: %s", exc)
                result["errors"].append(f"isp_metrics: {exc}")

        conn.last_sync_at = utcnow()
        conn.last_error = "; ".join(result["errors"]) or None
        session.commit()
        return result
    except Exception as exc:
        session.rollback()
        conn.last_error = str(exc)[:1000]
        session.add(conn)
        session.commit()
        raise
    finally:
        if own:
            client.close()


def sync_all(session_factory) -> None:
    with session_factory() as session:
        for conn in session.scalars(select(Connection)).all():
            try:
                res = sync_connection(session, conn)
                log.info("synced connection %s: %s", conn.name, res)
            except Exception as exc:
                log.error("sync of connection %s failed: %s", conn.name, exc)
