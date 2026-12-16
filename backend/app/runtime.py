"""Hub settings that administrators change in the web app (Administration → Settings).

The .env file supplies the starting values. A value saved in the hub overrides it, is stored in
the ``app_settings`` table (secrets encrypted with HUB_SECRET_KEY) and takes effect at once:
it is written onto the shared ``Settings`` object that the rest of the app reads.
"""
from __future__ import annotations

import logging
import os
from collections.abc import Callable
from dataclasses import dataclass

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import get_settings
from .models import AppSetting, utcnow
from .security import decrypt, encrypt

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Spec:
    key: str
    group: str
    label: str
    kind: str  # int | text | url | secret | choice
    help: str = ""
    min: int | None = None
    max: int | None = None
    choices: tuple[str, ...] = ()
    optional: bool = False
    min_length: int = 0
    readonly: bool = False


GROUPS = {
    "polling": "Polling and retention",
    "unifi": "UniFi API and webhook",
    "ai": "AI providers",
    "network": "Ports and addresses",
}

SPECS = [
    Spec("poll_interval_seconds", "polling", "Poll interval (seconds)", "int",
         "How often the hub polls the Site Manager API for monitored sites. UniFi rate-limits the API, so keep it at 60 or more.",
         min=60, max=86400),
    Spec("retention_days", "polling", "Keep history for (days)", "int",
         "Site health and ISP samples older than this are deleted. 0 keeps everything. Alarms, cases and AI runs are never pruned.",
         min=0, max=3650),
    Spec("unifi_api_base", "unifi", "Site Manager API address", "url",
         "Used for UniFi accounts added from now on. Change it only if Ubiquiti tells you to."),
    Spec("webhook_token", "unifi", "Webhook token", "secret",
         "The secret part of the alarm webhook URL. Changing it breaks the webhooks already set up in UniFi until you update them.",
         min_length=16),
    Spec("default_llm_provider", "ai", "Default AI provider", "choice",
         "Used for new agents that don't name a provider; existing agents keep their provider.", choices=("anthropic", "openai", "ollama")),
    Spec("anthropic_api_key", "ai", "Anthropic API key", "secret", "For Claude models.", optional=True),
    Spec("anthropic_model", "ai", "Claude model", "text"),
    Spec("openai_api_key", "ai", "OpenAI API key", "secret", optional=True),
    Spec("openai_model", "ai", "OpenAI model", "text"),
    Spec("openai_base_url", "ai", "OpenAI-compatible address", "url",
         "Leave empty for OpenAI itself; set it for Azure OpenAI or another compatible service.", optional=True),
    Spec("ollama_base_url", "ai", "Ollama address", "url", "A local model server, e.g. http://ollama:11434.", optional=True),
    Spec("ollama_model", "ai", "Ollama model", "text"),
    Spec("grafana_public_url", "network", "Grafana address", "url",
         "The address browsers use to reach Grafana, linked from Dashboards.", optional=True),
    Spec("grafana_api_url", "network", "Grafana API address (from the hub)", "url",
         "How the hub reaches Grafana to list its dashboards: http://grafana:3000 in the standard docker compose setup. "
         "Empty uses the Grafana address above.", optional=True),
    Spec("grafana_api_token", "network", "Grafana service account token", "secret",
         "Lets the hub list Grafana dashboards and create starter dashboards. Create one in Grafana under "
         "Administration → Service accounts (Editor role). Without it the hub uses Grafana's admin password from .env.",
         optional=True),
    Spec("hub_port", "network", "Hub port", "int",
         "Set by the deployment (HUB_PORT in .env, applied by docker compose), because it must be known before the hub starts.",
         readonly=True),
    Spec("grafana_port", "network", "Grafana port", "int",
         "Set by the deployment (GRAFANA_PORT in .env, applied by docker compose).", readonly=True),
]
BY_KEY = {s.key: s for s in SPECS}

# The .env (or built-in default) values, kept so that "Use .env value" can restore them.
_BASE: dict[str, object] = {}
# Called with the set of changed keys after an update (e.g. to reschedule the poller).
listeners: list[Callable[[set[str]], None]] = []


def _base() -> dict[str, object]:
    if not _BASE:
        s = get_settings()
        _BASE.update({spec.key: getattr(s, spec.key) for spec in SPECS})
    return _BASE


def _decode(spec: Spec, raw: str) -> object:
    if spec.kind == "secret":
        return decrypt(raw) if raw else ""
    if spec.kind == "int":
        return int(raw)
    return raw


def apply_saved(session: Session) -> None:
    """Load saved settings onto the shared Settings object. Run at startup."""
    _base()
    s = get_settings()
    for row in session.scalars(select(AppSetting)).all():
        spec = BY_KEY.get(row.key)
        if spec is None or spec.readonly:
            continue
        try:
            setattr(s, row.key, _decode(spec, row.value))
        except Exception as exc:  # e.g. HUB_SECRET_KEY changed: keep the .env value
            log.warning("ignoring saved setting %s: %s", row.key, exc)


def describe(session: Session) -> dict:
    base, s = _base(), get_settings()
    saved = {r.key: r for r in session.scalars(select(AppSetting)).all()}
    items = []
    for spec in SPECS:
        value = getattr(s, spec.key)
        row = saved.get(spec.key)
        env_set = spec.key.upper() in os.environ
        item = {
            "key": spec.key, "group": spec.group, "label": spec.label, "kind": spec.kind, "help": spec.help,
            "min": spec.min, "max": spec.max, "choices": list(spec.choices), "optional": spec.optional,
            "min_length": spec.min_length, "readonly": spec.readonly,
            "source": "hub" if row else ("env" if env_set else "default"),
            "updated_at": row.updated_at if row else None, "updated_by": row.updated_by if row else None,
        }
        if spec.kind == "secret":
            # Secrets never leave the server; the UI only learns whether one is set.
            item["is_set"] = bool(value)
            item["base_is_set"] = bool(base[spec.key])
        else:
            item["value"] = value
            item["base_value"] = base[spec.key]
        items.append(item)
    return {"groups": GROUPS, "settings": items}


def _validate(spec: Spec, value: object) -> object:
    if spec.readonly:
        raise HTTPException(422, f"{spec.label} is set by the deployment and can't be changed here")
    if spec.kind == "int":
        try:
            n = int(value)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            raise HTTPException(422, f"{spec.label} must be a whole number")
        if (spec.min is not None and n < spec.min) or (spec.max is not None and n > spec.max):
            raise HTTPException(422, f"{spec.label} must be between {spec.min} and {spec.max}")
        return n
    text = str(value if value is not None else "").strip()
    if not text and not spec.optional:
        raise HTTPException(422, f"{spec.label} can't be empty")
    if spec.kind == "url" and text and not text.startswith(("http://", "https://")):
        raise HTTPException(422, f"{spec.label} must start with http:// or https://")
    if spec.kind == "choice" and text not in spec.choices:
        raise HTTPException(422, f"{spec.label} must be one of {', '.join(spec.choices)}")
    if text and len(text) < spec.min_length:
        raise HTTPException(422, f"{spec.label} needs at least {spec.min_length} characters")
    if len(text) > 2000:
        raise HTTPException(422, f"{spec.label} is too long")
    return text


def update(session: Session, values: dict[str, object], reset: list[str], username: str) -> set[str]:
    """Save ``values`` and drop the saved value of each key in ``reset``. Returns the changed keys."""
    unknown = (set(values) | set(reset)) - set(BY_KEY)
    if unknown:
        raise HTTPException(422, f"Unknown settings: {', '.join(sorted(unknown))}")
    s, base = get_settings(), _base()
    clean = {k: _validate(BY_KEY[k], v) for k, v in values.items()}
    for key in reset:
        if BY_KEY[key].readonly:
            raise HTTPException(422, f"{BY_KEY[key].label} is set by the deployment")
    pending = dict(clean)
    pending.update({key: base[key] for key in reset})
    changed = {key for key, value in pending.items() if getattr(s, key) != value}
    for key, value in clean.items():
        spec = BY_KEY[key]
        if spec.kind == "secret" and value:
            try:
                stored = encrypt(str(value))
            except RuntimeError as exc:
                raise HTTPException(422, str(exc))
        else:
            stored = str(value)
        row = session.get(AppSetting, key) or AppSetting(key=key)
        row.value, row.updated_at, row.updated_by = stored, utcnow(), username
        session.add(row)
    for key in reset:
        row = session.get(AppSetting, key)
        if row:
            session.delete(row)
    session.commit()
    for key, value in pending.items():
        setattr(s, key, value)
    for listener in listeners:
        try:
            listener(changed)
        except Exception as exc:
            log.warning("settings listener failed: %s", exc)
    return changed


def reset_cache() -> None:
    """For tests: forget the captured .env values."""
    _BASE.clear()
