"""UniFi alarm webhook intake: map a payload to an ``AlarmEvent``.

UniFi Alarm Manager webhooks (Network and Protect) send JSON shaped roughly like::

    {
      "alarm": {
        "name": "Gateway offline",
        "sources": [{"device": "AABBCCDDEEFF", "type": "include"}],
        "conditions": [{"condition": {"type": "is", "source": "device_offline"}}],
        "triggers": [{"key": "device_offline", "device": "AABBCCDDEEFF",
                      "eventId": "...", "timestamp": 1733900000000}],
        "eventPath": "/...", "eventLocalLink": "https://..."
      },
      "timestamp": 1733900000000
    }

Older UniFi event formats use flat fields such as ``key``, ``msg``, ``subsystem``,
``site_id`` and ``datetime``. The mapper below looks in both places and always
keeps the raw payload, so mappings can be improved later without data loss.
The exact field set is a best guess until verified against real payloads.
"""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from sqlalchemy import select

from .hublayer import param_value
from .models import AlarmEvent, Device, Host, Site
from .unifi.sync import norm_mac, parse_ts

_CRITICAL = re.compile(r"offline|lost|down|disconnect|fail|intrus|tamper|critical|outage|rogue", re.I)
_WARNING = re.compile(r"warn|high|degrad|restart|reboot|retry|latency|loss|exceed|threshold", re.I)


def _first(*values: Any) -> Any:
    for v in values:
        if v not in (None, "", [], {}):
            return v
    return None


def infer_severity(*texts: Any, explicit: Any = None) -> str:
    if isinstance(explicit, str) and explicit:
        return explicit.lower()
    blob = " ".join(str(t) for t in texts if t)
    if _CRITICAL.search(blob):
        return "critical"
    if _WARNING.search(blob):
        return "warning"
    return "info"


def payload_hash(payload: Any) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()


def map_payload(payload: dict, *, site_hint: str | None = None, host_hint: str | None = None) -> AlarmEvent:
    alarm = payload.get("alarm") if isinstance(payload.get("alarm"), dict) else {}
    triggers = alarm.get("triggers") or []
    trigger = triggers[0] if triggers and isinstance(triggers[0], dict) else {}
    sources = alarm.get("sources") or []
    source0 = sources[0] if sources and isinstance(sources[0], dict) else {}
    conditions = alarm.get("conditions") or []
    cond0 = (conditions[0] or {}).get("condition", {}) if conditions and isinstance(conditions[0], dict) else {}

    params = payload.get("parameters") if isinstance(payload.get("parameters"), dict) else {}
    name = _first(alarm.get("name"), payload.get("name"), payload.get("title"), payload.get("key"))
    key = _first(trigger.get("key"), cond0.get("source"), payload.get("key"), payload.get("event"), payload.get("type"))
    mac = _first(
        trigger.get("device"),
        source0.get("device"),
        payload.get("device_mac"),
        payload.get("mac"),
        payload.get("sw"),
        payload.get("ap"),
        payload.get("gw"),
        params.get("UNIFIdeviceMac"),
    )
    message = _first(payload.get("msg"), payload.get("message"), alarm.get("description"), payload.get("text"))
    event_time = parse_ts(_first(trigger.get("timestamp"), payload.get("timestamp"), payload.get("datetime"), payload.get("time"), params.get("UNIFIutcTime")))
    device_name = _first(
        trigger.get("deviceName"),
        payload.get("device_name"),
        payload.get("sw_name"),
        payload.get("ap_name"),
        payload.get("gw_name"),
        params.get("UNIFIdeviceName"),
    )

    if alarm.get("eventPath", "").startswith("/protect") or "protect" in str(alarm.get("eventLocalLink", "")):
        source = "unifi-protect"
    elif alarm:
        source = "unifi-alarm-manager"
    else:
        source = _first(payload.get("app"), payload.get("subsystem"), "unifi")

    return AlarmEvent(
        event_time=event_time,
        source=str(source)[:50],
        alarm_name=str(name)[:300] if name else None,
        event_key=str(key)[:200] if key else None,
        severity=infer_severity(name, key, message, explicit=_first(payload.get("severity"), alarm.get("severity"))),
        device_mac=norm_mac(mac),
        device_name=str(device_name)[:200] if device_name else None,
        site_id=_first(site_hint, payload.get("site_id"), payload.get("siteId")),
        host_id=_first(host_hint, payload.get("host_id"), payload.get("hostId")),
        message=str(message) if message else None,
        link=_first(alarm.get("eventLocalLink"), payload.get("link"), payload.get("url")),
        payload_hash=payload_hash(payload),
        raw=payload,
    )


# -- where an alarm happened ---------------------------------------------------------------
# Parameters that name the console or site in UniFi Network's flat webhooks. ``UNIFIhost`` is
# the console's *name* (not its ID); the others are guesses kept for other UniFi apps.
CONSOLE_PARAMS = ("UNIFIhost", "UNIFIconsole", "UNIFIconsoleName", "UNIFIhostName", "UNIFIsite", "UNIFIsiteName",
                  "UNIFIsiteId", "host", "hostname", "console", "site", "site_name")


def _norm(value: Any) -> str:
    return " ".join(str(value).split()).lower() if value not in (None, "") else ""


def _site_candidates(session, value: Any, host_id: str | None = None) -> list:
    """Sites a ``?site=``/payload value can mean: the hub key, the UniFi site ID, or a site or
    console name. ``default`` (UniFi's internal name for every console's first site) matches many,
    so ``host_id`` narrows the choice when it is known."""

    v = _norm(value)
    if not v:
        return []
    exact = session.get(Site, str(value).strip())
    if exact is not None:
        return [exact]
    out = []
    for s in session.scalars(select(Site)).all():
        meta = (s.raw or {}).get("meta") or {}
        names = {_norm(s.unifi_site_id), _norm(s.name), _norm(s.description), _norm(meta.get("name")), _norm(meta.get("desc"))}
        if v in names:
            out.append(s)
    if host_id:
        narrowed = [s for s in out if s.host_id == host_id]
        out = narrowed or out
    return out


def _host_matches(session, value: Any) -> list:

    v = _norm(value)
    if not v:
        return []
    exact = session.get(Host, str(value).strip())
    if exact is not None:
        return [exact]
    return [h for h in session.scalars(select(Host)).all()
            if v in {_norm(h.name), _norm(((h.raw or {}).get("reportedState") or {}).get("hostname")), _norm(h.ip_address)}]


def _macs(event: AlarmEvent, device_param: str | None) -> list[str]:
    """MACs in the payload, the alarm's own device first, then any parameter that holds a MAC
    (clients, the other party of an IP conflict, …), so one known to the inventory locates the alarm."""
    raw = event.raw if isinstance(event.raw, dict) else {}
    params = raw.get("parameters") if isinstance(raw.get("parameters"), dict) else {}
    found: list[str] = []
    if device_param:

        found.append(param_value(raw, device_param))
    found.append(event.device_mac)
    for source in (params, raw):
        for k, v in source.items():
            if isinstance(v, str) and "mac" in k.lower():
                found.append(v)
    out = []
    for m in found:
        n = norm_mac(m) if isinstance(m, str) else None
        if n and len(n) == 17 and n not in out:
            out.append(n)
    return out


def resolve_location(session, event: AlarmEvent, rule=None) -> AlarmEvent:
    """Fill in the alarm's site, console and device name from what the payload carries.

    In order: a ``?site=`` / payload site value that names one hub site; a MAC the device
    inventory knows; the console named in the payload (``UNIFIhost`` for UniFi Network, or the
    parameter an alarm rule names); and finally, a console with a single site gives that site.
    A site value that matches no hub site, or several (``default``), is not kept as the site.
    Only empty columns are filled; the raw payload is untouched.
    """
    raw = event.raw if isinstance(event.raw, dict) else {}

    # A site value: keep it only if it names exactly one known site (narrowed by console).
    unknown_site = None
    if event.site_id and session.get(Site, event.site_id) is None:
        given = event.site_id
        matches = _site_candidates(session, given, event.host_id)
        event.site_id = matches[0].id if len(matches) == 1 else None
        if not matches:
            unknown_site = given  # kept as a last resort: it may name a site discovered later
    if event.host_id and session.get(Host, event.host_id) is None:
        hosts = _host_matches(session, event.host_id)
        if len(hosts) == 1:
            event.host_id = hosts[0].id

    # Devices the inventory knows.
    for i, mac in enumerate(_macs(event, rule.device_param if rule else None)):
        dev = session.scalars(select(Device).where(Device.mac == mac)).first()
        if dev is None:
            continue
        if i == 0 or mac == event.device_mac:
            event.device_mac = event.device_mac or mac
            event.device_name = event.device_name or dev.name
        event.site_id = event.site_id or dev.site_id
        event.host_id = event.host_id or dev.host_id
        if event.site_id and event.host_id:
            break

    # The console (or site) named in the payload.
    if not event.site_id or not event.host_id:
        names = [rule.site_param] if rule and rule.site_param else []
        for name in names + list(CONSOLE_PARAMS):
            value = param_value(raw, name)
            if value in (None, ""):
                continue
            sites = _site_candidates(session, value, event.host_id)
            if not event.site_id and len(sites) == 1:
                event.site_id = sites[0].id
                event.host_id = event.host_id or sites[0].host_id
                break
            hosts = _host_matches(session, value)
            if len(hosts) == 1:
                event.host_id = event.host_id or hosts[0].id
                break

    # A console with one site.
    if not event.site_id and event.host_id:
        on_host = session.scalars(select(Site.id).where(Site.host_id == event.host_id)).all()
        if len(on_host) == 1:
            event.site_id = on_host[0]
    if event.site_id and not event.host_id:
        site = session.get(Site, event.site_id)
        event.host_id = site.host_id if site else None
    event.site_id = event.site_id or unknown_site
    return event
