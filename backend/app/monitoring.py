"""Priority view: what needs attention across the estate, most urgent first.

Everything here is derived from data the hub already stores (latest site snapshots,
console and device state, ISP samples and recent alarms). Nothing is acknowledged or
stored; an issue disappears when the underlying data recovers.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .config import get_settings
from .models import AlarmEvent, Connection, Device, Host, IspMetric, Site, SiteSnapshot

LEVELS = {"critical": 0, "warning": 1, "info": 2}

# Thresholds for ISP quality over the last hour.
LATENCY_WARN_MS = 100
LOSS_WARN_PCT = 2.0
LOSS_CRIT_PCT = 10.0
WAN_UPTIME_WARN_PCT = 99.0


def _aware(dt: datetime | None) -> datetime | None:
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _issue(level, kind, title, detail="", site=None, since=None, count=None, target=None):
    return {"level": level, "kind": kind, "title": title, "detail": detail,
            "site_id": site.id if site else None, "site_name": (site.name or site.id) if site else None,
            "since": since, "count": count, "target": target}


def priority(session: Session, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    s = get_settings()
    sites = session.scalars(select(Site).where(Site.monitored.is_(True)).order_by(Site.name)).all()
    hosts = {h.id: h for h in session.scalars(select(Host)).all()}
    issues: list[dict] = []
    site_level: dict[str, str] = {}

    # Accounts that fail to sync make everything else stale.
    for conn in session.scalars(select(Connection).where(Connection.last_error.is_not(None))).all():
        issues.append(_issue("warning", "sync", f"UniFi account “{conn.name}” is not syncing cleanly",
                             conn.last_error[:300], since=conn.last_sync_at, target="setup"))

    stale_after = timedelta(seconds=max(s.poll_interval_seconds * 3, 900))
    hour_ago = now - timedelta(hours=1)
    isp_hour = {
        r.site_id: r for r in session.execute(
            select(IspMetric.site_id, func.avg(IspMetric.avg_latency_ms).label("lat"),
                   func.max(IspMetric.packet_loss_pct).label("loss"))
            .where(IspMetric.ts >= hour_ago).group_by(IspMetric.site_id)
        ).all()
    }
    sites_per_host = Counter(site.host_id for site in sites)

    for site in sites:
        latest = session.scalars(
            select(SiteSnapshot).where(SiteSnapshot.site_id == site.id).order_by(SiteSnapshot.ts.desc()).limit(1)
        ).first()
        host = hosts.get(site.host_id) if site.host_id else None
        found: list[dict] = []
        if host is not None and host.is_online is False:
            found.append(_issue("critical", "console", f"Console {host.name or host.id} is offline",
                                "The UniFi console is not connected to the cloud; site data and alarms stop until it is back.",
                                site, since=host.last_seen_at, target=f"site:{site.id}"))
        if latest is None:
            found.append(_issue("info", "nodata", "Waiting for the first poll", "", site, target=f"site:{site.id}"))
        else:
            ts = _aware(latest.ts)
            if now - ts > stale_after:
                found.append(_issue("warning", "stale", "Site data is out of date",
                                    f"Last successful poll {int((now - ts).total_seconds() // 60)} minutes ago.",
                                    site, since=ts, target=f"site:{site.id}"))
            if latest.offline_devices:
                names = []
                # Device rows are attached to a site only when its console has one site.
                q = select(Device.name).where(Device.status == "offline")
                q = q.where(Device.site_id == site.id) if sites_per_host[site.host_id] == 1 else q.where(Device.host_id == site.host_id)
                names = [n for n in session.scalars(q.limit(6)).all() if n]
                found.append(_issue("critical", "offline",
                                    f"{latest.offline_devices} device{'s' if latest.offline_devices != 1 else ''} offline",
                                    ", ".join(names[:5]) + (" …" if len(names) > 5 else ""), site,
                                    since=ts, count=latest.offline_devices, target=f"site:{site.id}"))
            if latest.wan_uptime_pct is not None and latest.wan_uptime_pct < WAN_UPTIME_WARN_PCT:
                found.append(_issue("warning", "wan", f"WAN uptime {latest.wan_uptime_pct:.1f}%",
                                    "Below 99% in UniFi's latest site statistics.", site, since=ts, target=f"site:{site.id}"))
            if latest.critical_notifications:
                found.append(_issue("warning", "notifications",
                                    f"{latest.critical_notifications} critical notification{'s' if latest.critical_notifications != 1 else ''} in UniFi",
                                    "Reported by the console; open UniFi to review them.", site, since=ts,
                                    count=latest.critical_notifications, target=f"site:{site.id}"))
            if latest.pending_update_devices:
                found.append(_issue("info", "updates", f"{latest.pending_update_devices} firmware update{'s' if latest.pending_update_devices != 1 else ''} available",
                                    "", site, count=latest.pending_update_devices, target=f"site:{site.id}"))
        isp = isp_hour.get(site.id)
        if isp is not None:
            if isp.loss is not None and isp.loss >= LOSS_WARN_PCT:
                found.append(_issue("critical" if isp.loss >= LOSS_CRIT_PCT else "warning", "isp",
                                    f"Packet loss up to {isp.loss:.1f}% in the last hour", "", site, target=f"site:{site.id}"))
            if isp.lat is not None and isp.lat >= LATENCY_WARN_MS:
                found.append(_issue("warning", "isp", f"ISP latency averaging {isp.lat:.0f} ms in the last hour", "", site,
                                    target=f"site:{site.id}"))
        issues.extend(found)
        worst = min((LEVELS[i["level"]] for i in found if i["level"] != "info"), default=None)
        site_level[site.id] = "ok" if worst is None else ("critical" if worst == 0 else "warning")

    # Recent alarms, grouped so a burst of the same alarm is one line.
    alarm_groups: dict[tuple, dict] = {}
    rows = session.scalars(
        select(AlarmEvent).where(AlarmEvent.received_at >= now - timedelta(hours=24)).order_by(AlarmEvent.id.desc()).limit(2000)
    ).all()
    site_by_id = {site.id: site for site in sites}
    for a in rows:
        key = (a.alarm_name or a.event_key or "Alarm", a.site_id, a.severity or "info")
        g = alarm_groups.get(key)
        if g is None:
            g = alarm_groups[key] = {"name": key[0], "site_id": a.site_id, "severity": key[2], "count": 0,
                                     "last": _aware(a.received_at), "first": _aware(a.received_at), "last_id": a.id,
                                     "devices": Counter()}
        g["count"] += 1
        g["first"] = _aware(a.received_at)
        if a.device_name or a.device_mac:
            g["devices"][a.device_name or a.device_mac] += 1
    for g in alarm_groups.values():
        recent = g["last"] >= hour_ago
        sev = g["severity"]
        level = "critical" if sev == "critical" and recent else "warning" if sev in ("critical", "warning") and recent else "info"
        site = site_by_id.get(g["site_id"])
        devices = ", ".join(d for d, _ in g["devices"].most_common(3))
        times = f"{g['count']}× in 24 h" if g["count"] > 1 else "once"
        issues.append(_issue(level, "alarm", g["name"], f"{times}" + (f" · {devices}" if devices else ""),
                             site, since=g["last"], count=g["count"], target=f"alarm:{g['last_id']}"))
        if site and recent and level != "info":
            current = site_level.get(site.id, "ok")
            if current == "ok" or (current == "warning" and level == "critical"):
                site_level[site.id] = level

    issues.sort(key=lambda i: (LEVELS[i["level"]], -(_aware(i["since"]) or datetime.min.replace(tzinfo=timezone.utc)).timestamp()))
    counts = Counter(i["level"] for i in issues)
    by_level = defaultdict(int)
    for lvl in site_level.values():
        by_level[lvl] += 1
    overall = "critical" if counts["critical"] else "warning" if counts["warning"] else "ok"
    return {
        "generated_at": now,
        "overall": overall,
        "counts": {"critical": counts["critical"], "warning": counts["warning"], "info": counts["info"]},
        "sites": {"total": len(sites), "critical": by_level["critical"], "warning": by_level["warning"], "ok": by_level["ok"]},
        "site_levels": site_level,
        "issues": issues[:200],
    }
