"""The hub's own layer over UniFi data.

UniFi is the source of truth: synced rows (sites, hosts, devices, snapshots) and received alarms
are never changed by anything here. What the hub *shows* is that source data with the operator's
layer applied on top, in increasing order of influence:

1. **Comments** (sites and alarms): notes only; they change nothing that is shown.
2. **Alarm rules** (per alarm type): display name, severity, description, which details show,
   and which payload parameter locates the alarm's console or site.
3. **Overlays** (per site or alarm): a display name, a description and a flag. A flag pulls the
   object into Monitor → Needs attention whatever its source state.
4. **Mutes** (per issue): hide an issue from Monitor until it clears, until a date, or for good.
   Muted issues are still listed, under "Muted", and the alarm log keeps every alarm.

Every response that applies the layer also carries the source values, so the UI can always show
what UniFi itself said.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from fnmatch import fnmatchcase
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from .models import AlarmComment, AlarmEvent, AlarmRule, Host, Mute, Overlay, Site, SiteComment

SEVERITIES = ("critical", "warning", "info")
MUTE_MODES = ("until_clear", "until", "permanent")
# An alarm "clears" when the same alarm has been quiet this long; its next event is a new episode.
ALARM_EPISODE_GAP = timedelta(hours=1)

# Standard fields an alarm rule can show, in the default order.
STANDARD_FIELDS = {
    "device": "Device",
    "site": "Site",
    "console": "Console",
    "message": "Message",
    "event_key": "Event key",
    "source": "Source",
}
DEFAULT_FIELDS = ["device", "site", "message"]


def aware(dt: datetime | None) -> datetime | None:
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=timezone.utc)


# -- identities -------------------------------------------------------------------------
def alarm_type_key(alarm_name: str | None, event_key: str | None) -> str:
    """The stable identity of an alarm type: its name (what UniFi and operators call it),
    else its event key. Lower-case so "Gateway Offline" and "Gateway offline" are one type."""
    return " ".join(str(alarm_name or event_key or "alarm").split()).lower()[:300]


def fingerprint(kind: str, site_id: str | None, detail: str = "") -> str:
    """Identity of one Monitor issue, used by mutes. ``|`` separates the parts because site keys
    contain ``@`` and ``:``. Mutes may use ``*`` wildcards, e.g. ``alarm|*|<type>`` (an alarm type
    at every site) or ``*|<site>|*`` (everything at one site)."""
    return f"{kind}|{site_id or '-'}|{detail}"


def alarm_fingerprint(site_id: str | None, type_key: str) -> str:
    return fingerprint("alarm", site_id, type_key)


# -- loading ------------------------------------------------------------------------------
@dataclass
class Layer:
    """Everything needed to present sites and alarms, loaded once per request."""

    site_overlays: dict[str, Overlay] = field(default_factory=dict)
    alarm_overlays: dict[str, Overlay] = field(default_factory=dict)
    rules: dict[str, AlarmRule] = field(default_factory=dict)
    mutes: list[Mute] = field(default_factory=list)
    sites: dict[str, Site] = field(default_factory=dict)
    hosts: dict[str, Host] = field(default_factory=dict)

    def site_name(self, site_id: str | None) -> str | None:
        if not site_id:
            return None
        o = self.site_overlays.get(site_id)
        if o and o.name:
            return o.name
        site = self.sites.get(site_id)
        return (site.name or site.unifi_site_id) if site else site_id

    def rule_for(self, alarm_name: str | None, event_key: str | None) -> AlarmRule | None:
        rule = self.rules.get(alarm_type_key(alarm_name, event_key))
        if rule is None and alarm_name and event_key:
            rule = self.rules.get(alarm_type_key(None, event_key))
        return rule

    def mute_for(self, fp: str, now: datetime | None = None, *, event_time: datetime | None = None) -> Mute | None:
        """The mute that hides ``fp``, if any. For alarms, ``event_time`` decides whether an
        "until it clears" mute still covers this event or the alarm has started a new episode."""
        now = now or datetime.now(timezone.utc)
        for m in self.mutes:
            if not (m.fingerprint == fp or fnmatchcase(fp, m.fingerprint)):
                continue
            if m.mode == "until" and m.until and aware(m.until) <= now:
                continue
            if (m.mode == "until_clear" and event_time is not None and m.last_active_at is not None
                    and aware(event_time) - aware(m.last_active_at) > ALARM_EPISODE_GAP):
                continue
            return m
        return None


def load_layer(session: Session, *, with_sites: bool = True) -> Layer:
    layer = Layer()
    for o in session.scalars(select(Overlay)).all():
        (layer.site_overlays if o.object_type == "site" else layer.alarm_overlays)[o.object_key] = o
    layer.rules = {r.match_key: r for r in session.scalars(select(AlarmRule)).all()}
    layer.mutes = list(session.scalars(select(Mute).order_by(Mute.id)).all())
    if with_sites:
        layer.sites = {s.id: s for s in session.scalars(select(Site)).all()}
        layer.hosts = {h.id: h for h in session.scalars(select(Host)).all()}
    return layer


# -- presentation -------------------------------------------------------------------------
def overlay_dict(o: Overlay | None) -> dict | None:
    if o is None:
        return None
    return {"name": o.name, "description": o.description, "flagged": o.flagged, "flag_level": o.flag_level,
            "flag_note": o.flag_note, "flagged_by": o.flagged_by, "flagged_at": o.flagged_at,
            "updated_by": o.updated_by, "updated_at": o.updated_at}


def mute_dict(m: Mute | None) -> dict | None:
    if m is None:
        return None
    return {"id": m.id, "fingerprint": m.fingerprint, "mode": m.mode, "until": m.until, "reason": m.reason,
            "title": m.title, "site_id": m.site_id, "created_by": m.created_by, "created_at": m.created_at,
            "last_active_at": m.last_active_at}


def rule_dict(r: AlarmRule) -> dict:
    return {"id": r.id, "match_key": r.match_key, "display_name": r.display_name, "severity": r.severity,
            "description": r.description, "visible_fields": r.visible_fields or [], "site_param": r.site_param,
            "device_param": r.device_param, "updated_by": r.updated_by, "updated_at": r.updated_at}


def site_view(site: Site, layer: Layer) -> dict:
    """The hub's view of a site: the source name stays in ``name``; ``display_name`` applies the overlay."""
    host = layer.hosts.get(site.host_id) if site.host_id else None
    o = layer.site_overlays.get(site.id)
    return {
        "display_name": (o.name if o and o.name else None) or site.name or site.unifi_site_id,
        "host_name": host.name if host else None,
        "gateway_model": host.model if host else None,
        "overlay": overlay_dict(o),
    }


def payload_params(raw: Any) -> dict:
    """Flat UniFi Network webhooks put their detail in ``parameters``; others use top-level keys."""
    if not isinstance(raw, dict):
        return {}
    params = raw.get("parameters")
    return params if isinstance(params, dict) else {}


def param_value(raw: Any, name: str) -> Any:
    params = payload_params(raw)
    if name in params:
        return params[name]
    if isinstance(raw, dict):
        if name in raw and not isinstance(raw[name], (dict, list)):
            return raw[name]
        alarm = raw.get("alarm")
        if isinstance(alarm, dict) and name in alarm and not isinstance(alarm[name], (dict, list)):
            return alarm[name]
    return None


def param_names(raw: Any) -> list[str]:
    """Scalar keys an alarm payload carries, offered as fields an alarm rule can show."""
    names = [k for k, v in payload_params(raw).items() if not isinstance(v, (dict, list))]
    if isinstance(raw, dict):
        names += [k for k, v in raw.items() if k not in ("parameters", "alarm") and not isinstance(v, (dict, list))]
    return list(dict.fromkeys(names))


def field_label(key: str) -> str:
    if key.startswith("param:"):
        name = key[6:]
        return name[5:] if name.startswith("UNIFI") and len(name) > 5 else name
    return STANDARD_FIELDS.get(key, key)


def alarm_view(a: AlarmEvent, layer: Layer, now: datetime | None = None) -> dict:
    """The hub's presentation of one alarm, on top of its source columns."""
    type_key = alarm_type_key(a.alarm_name, a.event_key)
    rule = layer.rule_for(a.alarm_name, a.event_key)
    o = layer.alarm_overlays.get(str(a.id))
    fp = alarm_fingerprint(a.site_id, type_key)
    mute = layer.mute_for(fp, now, event_time=a.received_at)
    host = layer.hosts.get(a.host_id) if a.host_id else None
    if host is None and a.site_id and (site := layer.sites.get(a.site_id)) and site.host_id:
        host = layer.hosts.get(site.host_id)
    values = {
        "device": a.device_name or a.device_mac,
        "site": layer.site_name(a.site_id),
        "console": host.name if host else None,
        "message": a.message,
        "event_key": a.event_key,
        "source": a.source,
    }
    details = []
    for key in (rule.visible_fields if rule and rule.visible_fields else DEFAULT_FIELDS):
        value = param_value(a.raw, key[6:]) if key.startswith("param:") else values.get(key)
        if value not in (None, ""):
            details.append({"key": key, "label": field_label(key), "value": str(value)})
    return {
        "type_key": type_key,
        "display_name": (o.name if o and o.name else None) or (rule.display_name if rule else None)
        or a.alarm_name or a.event_key or "Alarm",
        "display_severity": (rule.severity if rule and rule.severity else None) or a.severity or "info",
        "site_name": layer.site_name(a.site_id),
        "gateway_model": host.model if host else None,
        "type_description": rule.description if rule else None,
        "rule_id": rule.id if rule else None,
        "details": details,
        "overlay": overlay_dict(o),
        "fingerprint": fp,
        "muted": mute_dict(mute),
    }


# -- mutes ----------------------------------------------------------------------------------
def reconcile_mutes(session: Session, issues: list[dict], now: datetime) -> tuple[list[dict], list[dict], int]:
    """Split ``issues`` into (shown, muted) and expire mutes whose issue has cleared.

    "Until it clears" means different things for the two kinds of issue: a state issue (device
    offline, ISP loss, …) clears as soon as it is no longer present; an alarm clears once it has
    been quiet for ``ALARM_EPISODE_GAP``, and its next event starts a new episode that shows again.
    Returns the number of mutes removed because their issue cleared or their date passed.
    """
    mutes = list(session.scalars(select(Mute)).all())
    if not mutes:
        return issues, [], 0
    expired: list[int] = []
    touched: dict[int, datetime] = {}
    hidden: dict[int, Mute] = {}  # id(issue) -> mute
    for m in mutes:
        if m.mode == "until" and m.until and aware(m.until) <= now:
            expired.append(m.id)
            continue
        matches = [i for i in issues if i.get("fingerprint") and i["kind"] != "flag"
                   and (i["fingerprint"] == m.fingerprint or fnmatchcase(i["fingerprint"], m.fingerprint))]
        if m.mode != "until_clear":
            for i in matches:
                hidden.setdefault(id(i), m)
            continue
        last = aware(m.last_active_at)
        if m.fingerprint.startswith("alarm|"):
            latest = max((aware(i["since"]) for i in matches if i.get("since")), default=None)
            if latest is None:
                if last is None or now - last > ALARM_EPISODE_GAP:
                    expired.append(m.id)
                continue
            if last is not None and latest - last > ALARM_EPISODE_GAP:
                expired.append(m.id)  # quiet for a while, then a new event: show it
                continue
            if last is None or latest > last:
                touched[m.id] = latest
        else:
            active = [i for i in matches if i["level"] != "info" or i["kind"] in ("updates", "nodata")]
            if not active:
                expired.append(m.id)
                continue
            touched[m.id] = now
        for i in matches:
            hidden.setdefault(id(i), m)
    if expired:
        session.execute(delete(Mute).where(Mute.id.in_(expired)))
    for mute_id, ts in touched.items():
        session.execute(update(Mute).where(Mute.id == mute_id).values(last_active_at=ts))
    if expired or touched:
        session.commit()
    shown, muted = [], []
    for i in issues:
        m = hidden.get(id(i))
        if m is not None and m.id not in expired:
            muted.append({**i, "mute": mute_dict(m)})
        else:
            shown.append(i)
    return shown, muted, len(expired)


def comment_counts(session: Session) -> tuple[dict[str, int], dict[int, int]]:
    sites = dict(session.execute(select(SiteComment.site_id, func.count()).group_by(SiteComment.site_id)).all())
    alarms = dict(session.execute(select(AlarmComment.alarm_id, func.count()).group_by(AlarmComment.alarm_id)).all())
    return sites, alarms
