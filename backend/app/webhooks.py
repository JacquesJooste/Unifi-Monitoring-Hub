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

from .models import AlarmEvent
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
