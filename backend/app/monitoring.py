"""Priority view: what needs attention across the estate, most urgent first.

Everything here is derived from data the hub already stores (latest site snapshots,
console and device state, ISP samples and recent alarms); an issue disappears when the
underlying data recovers. The hub's own layer (``hublayer``) is applied on top: display names
and alarm rules, flags that pull a site or alarm into view, and mutes that hide an issue.
Every issue carries a ``fingerprint``, the identity a mute refers to.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .config import get_settings
from .hublayer import alarm_fingerprint, alarm_type_key, fingerprint, load_layer, reconcile_mutes
from .models import AlarmEvent, Connection, Device, IspMetric, Overlay, SiteSnapshot

LEVELS = {"critical": 0, "warning": 1, "info": 2}

# Thresholds for ISP quality over the last hour.
LATENCY_WARN_MS = 100
LOSS_WARN_PCT = 2.0
LOSS_CRIT_PCT = 10.0
WAN_UPTIME_WARN_PCT = 99.0


def _aware(dt: datetime | None) -> datetime | None:
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def priority(session: Session, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    s = get_settings()
    layer = load_layer(session)
    sites = sorted((x for x in layer.sites.values() if x.monitored), key=lambda x: (layer.site_name(x.id) or "").lower())
    hosts = layer.hosts
    issues: list[dict] = []

    def issue(level, kind, title, detail="", site=None, since=None, count=None, target=None, fp_detail="", fp=None, **extra):
        site_id = site.id if site else None
        return {"level": level, "kind": kind, "title": title, "detail": detail, "site_id": site_id,
                "site_name": layer.site_name(site_id), "since": since, "count": count, "target": target,
                "fingerprint": fp or fingerprint(kind, site_id, fp_detail), **extra}

    # Accounts that fail to sync make everything else stale.
    for conn in session.scalars(select(Connection).where(Connection.last_error.is_not(None))).all():
        issues.append(issue("warning", "sync", f"UniFi account “{conn.name}” is not syncing cleanly",
                            conn.last_error[:300], since=conn.last_sync_at, target="setup", fp_detail=str(conn.id)))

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
        target = f"site:{site.id}"
        if host is not None and host.is_online is False:
            issues.append(issue("critical", "console", f"Console {host.name or host.id} is offline",
                                "The UniFi console is not connected to the cloud; site data and alarms stop until it is back.",
                                site, since=host.last_seen_at, target=target))
        if latest is None:
            issues.append(issue("info", "nodata", "Waiting for the first poll", "", site, target=target))
        else:
            ts = _aware(latest.ts)
            if now - ts > stale_after:
                issues.append(issue("warning", "stale", "Site data is out of date",
                                    f"Last successful poll {int((now - ts).total_seconds() // 60)} minutes ago.",
                                    site, since=ts, target=target))
            if latest.offline_devices:
                # Device rows are attached to a site only when its console has one site.
                q = select(Device.name).where(Device.status == "offline")
                q = q.where(Device.site_id == site.id) if sites_per_host[site.host_id] == 1 else q.where(Device.host_id == site.host_id)
                names = [n for n in session.scalars(q.limit(6)).all() if n]
                issues.append(issue("critical", "offline",
                                    f"{latest.offline_devices} device{'s' if latest.offline_devices != 1 else ''} offline",
                                    ", ".join(names[:5]) + (" …" if len(names) > 5 else ""), site,
                                    since=ts, count=latest.offline_devices, target=target))
            if latest.wan_uptime_pct is not None and latest.wan_uptime_pct < WAN_UPTIME_WARN_PCT:
                issues.append(issue("warning", "wan", f"WAN uptime {latest.wan_uptime_pct:.1f}%",
                                    "Below 99% in UniFi's latest site statistics.", site, since=ts, target=target))
            if latest.critical_notifications:
                issues.append(issue("warning", "notifications",
                                    f"{latest.critical_notifications} critical notification{'s' if latest.critical_notifications != 1 else ''} in UniFi",
                                    "Reported by the console; open UniFi to review them.", site, since=ts,
                                    count=latest.critical_notifications, target=target))
            if latest.pending_update_devices:
                issues.append(issue("info", "updates", f"{latest.pending_update_devices} firmware update{'s' if latest.pending_update_devices != 1 else ''} available",
                                    "", site, count=latest.pending_update_devices, target=target))
        isp = isp_hour.get(site.id)
        if isp is not None:
            if isp.loss is not None and isp.loss >= LOSS_WARN_PCT:
                issues.append(issue("critical" if isp.loss >= LOSS_CRIT_PCT else "warning", "isp",
                                    f"Packet loss up to {isp.loss:.1f}% in the last hour", "", site, target=target,
                                    fp=fingerprint("isp-loss", site.id)))
            if isp.lat is not None and isp.lat >= LATENCY_WARN_MS:
                issues.append(issue("warning", "isp", f"ISP latency averaging {isp.lat:.0f} ms in the last hour", "", site,
                                    target=target, fp=fingerprint("isp-latency", site.id)))

    # Recent alarms, grouped by alarm type and site so a burst of the same alarm is one line.
    # Alarm rules decide the name and severity shown.
    alarm_groups: dict[tuple, dict] = {}
    rows = session.scalars(
        select(AlarmEvent).where(AlarmEvent.received_at >= now - timedelta(hours=24)).order_by(AlarmEvent.id.desc()).limit(2000)
    ).all()
    site_by_id = layer.sites
    for a in rows:
        type_key = alarm_type_key(a.alarm_name, a.event_key)
        key = (type_key, a.site_id)
        g = alarm_groups.get(key)
        if g is None:
            rule = layer.rule_for(a.alarm_name, a.event_key)
            g = alarm_groups[key] = {
                "name": (rule.display_name if rule and rule.display_name else None) or a.alarm_name or a.event_key or "Alarm",
                "type_key": type_key, "site_id": a.site_id,
                "severity": (rule.severity if rule and rule.severity else None) or a.severity or "info",
                "count": 0, "last": _aware(a.received_at), "first": _aware(a.received_at), "last_id": a.id,
                "devices": Counter()}
        g["count"] += 1
        g["first"] = _aware(a.received_at)
        if a.device_name or a.device_mac:
            g["devices"][a.device_name or a.device_mac] += 1
    for g in alarm_groups.values():
        recent = g["last"] >= hour_ago
        sev = g["severity"]
        level = "critical" if sev == "critical" and recent else "warning" if sev in ("critical", "warning") and recent else "info"
        site = site_by_id.get(g["site_id"]) if g["site_id"] else None
        devices = ", ".join(d for d, _ in g["devices"].most_common(3))
        times = f"{g['count']}× in 24 h" if g["count"] > 1 else "once"
        issues.append({
            **issue(level, "alarm", g["name"], f"{times}" + (f" · {devices}" if devices else ""), site,
                    since=g["last"], count=g["count"], target=f"alarm:{g['last_id']}",
                    fp=alarm_fingerprint(g["site_id"], g["type_key"]), type_key=g["type_key"]),
            # An alarm whose site is not monitored (or not known) still names it.
            "site_id": g["site_id"], "site_name": layer.site_name(g["site_id"]),
        })

    # Flags: an operator says "look at this", whatever the source data says. Flags can't be muted.
    for o in session.scalars(select(Overlay).where(Overlay.flagged.is_(True))).all():
        level = o.flag_level if o.flag_level in ("critical", "warning") else "warning"
        note = o.flag_note or ""
        by = f"Flagged by {o.flagged_by}" if o.flagged_by else "Flagged"
        if o.object_type == "site":
            site = site_by_id.get(o.object_key)
            if site is None:
                continue
            issues.append(issue(level, "flag", note or "Flagged for attention", by, site, since=o.flagged_at,
                                target=f"site:{site.id}", fp=fingerprint("flag", site.id, "site")))
        elif o.object_type == "alarm" and o.object_key.isdigit():
            a = session.get(AlarmEvent, int(o.object_key))
            if a is None:
                continue
            rule = layer.rule_for(a.alarm_name, a.event_key)
            name = o.name or (rule.display_name if rule and rule.display_name else None) or a.alarm_name or a.event_key or "Alarm"
            site = site_by_id.get(a.site_id) if a.site_id else None
            issues.append({**issue(level, "flag", f"Flagged alarm: {name}", " · ".join(x for x in (note, by) if x), site,
                                   since=o.flagged_at, target=f"alarm:{a.id}", fp=fingerprint("flag", a.site_id, f"alarm:{a.id}")),
                           "site_id": a.site_id, "site_name": layer.site_name(a.site_id)})

    shown, muted, _cleared = reconcile_mutes(session, issues, now)

    site_level: dict[str, str] = {site.id: "ok" for site in sites}
    for i in shown:
        sid = i["site_id"]
        if sid not in site_level or i["level"] == "info":
            continue
        # Old alarms are information only; only recent ones (critical/warning) colour a site.
        if site_level[sid] == "ok" or (site_level[sid] == "warning" and i["level"] == "critical"):
            site_level[sid] = i["level"]

    def order(i):
        flag_first = 0 if i["kind"] == "flag" else 1
        return (LEVELS[i["level"]], flag_first, -(_aware(i["since"]) or datetime.min.replace(tzinfo=timezone.utc)).timestamp())

    shown.sort(key=order)
    muted.sort(key=order)
    counts = Counter(i["level"] for i in shown)
    by_level = defaultdict(int)
    for lvl in site_level.values():
        by_level[lvl] += 1
    overall = "critical" if counts["critical"] else "warning" if counts["warning"] else "ok"
    return {
        "generated_at": now,
        "overall": overall,
        "counts": {"critical": counts["critical"], "warning": counts["warning"], "info": counts["info"], "muted": len(muted)},
        "sites": {"total": len(sites), "critical": by_level["critical"], "warning": by_level["warning"], "ok": by_level["ok"]},
        "site_levels": site_level,
        "issues": shown[:200],
        "muted": muted[:200],
    }


def reconcile(session_factory) -> None:
    """Scheduled: evaluate the priority view so "until it clears" mutes expire on time even when
    nobody has the Monitor open."""
    with session_factory() as session:
        priority(session)
