"""API for the hub's own layer over UniFi data (see ``app.hublayer``).

Who may do what follows the same "increasing influence" order as the layer itself:
anyone signed in can comment and flag; changing names, descriptions, alarm rules and mutes
needs the Configuration permission.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import case, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..auth import CurrentUser, current_user, require
from ..db import get_session
from ..hublayer import (DEFAULT_FIELDS, MUTE_MODES, SEVERITIES, STANDARD_FIELDS, alarm_type_key, field_label, load_layer,
                        mute_dict, overlay_dict, param_names, rule_dict)
from ..models import AlarmEvent, AlarmRule, Mute, Overlay, Site, SiteComment, utcnow
from ..webhooks import resolve_location

router = APIRouter(prefix="/api")


def _who(user: CurrentUser) -> str:
    return user.display_name or user.username


# -- overlays: names, descriptions and flags ------------------------------------------------
class OverlayIn(BaseModel):
    """Only the fields sent are changed. An empty name or description returns to the source value."""

    name: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, max_length=20000)
    flagged: bool | None = None
    flag_level: str | None = Field(default=None, pattern="^(warning|critical)$")
    flag_note: str | None = Field(default=None, max_length=2000)


def _apply_overlay(session: Session, object_type: str, key: str, body: OverlayIn, user: CurrentUser) -> dict:
    sent = body.model_fields_set
    if sent & {"name", "description"} and not user.can("configure"):
        raise HTTPException(403, "Your role doesn't allow renaming or describing (Configuration)")
    o = session.scalars(select(Overlay).where(Overlay.object_type == object_type, Overlay.object_key == key)).first()
    if o is None:
        o = Overlay(object_type=object_type, object_key=key, flagged=False, flag_level="warning")
        session.add(o)
    if "name" in sent:
        o.name = (body.name or "").strip() or None
    if "description" in sent:
        o.description = (body.description or "").strip() or None
    if "flag_level" in sent and body.flag_level:
        o.flag_level = body.flag_level
    if "flag_note" in sent:
        o.flag_note = (body.flag_note or "").strip() or None
    if "flagged" in sent and body.flagged is not None and body.flagged != o.flagged:
        o.flagged = body.flagged
        o.flagged_by, o.flagged_at = (_who(user), utcnow()) if body.flagged else (None, None)
        if not body.flagged:
            o.flag_note = None
    o.updated_by, o.updated_at = _who(user), utcnow()
    if not (o.name or o.description or o.flagged):
        # Nothing left to apply: the object shows its source values again.
        if o.id:
            session.delete(o)
        else:
            session.expunge(o)
        session.commit()
        return {"overlay": None}
    try:
        session.commit()
    except IntegrityError:  # created concurrently: apply the change to that row instead
        session.rollback()
        return _apply_overlay(session, object_type, key, body, user)
    return {"overlay": overlay_dict(o)}


@router.put("/sites/{site_id}/overlay")
def set_site_overlay(site_id: str, body: OverlayIn, user: CurrentUser = Depends(current_user),
                     session: Session = Depends(get_session)):
    session.get(Site, site_id) or _404()
    return _apply_overlay(session, "site", site_id, body, user)


@router.put("/alarms/{alarm_id}/overlay")
def set_alarm_overlay(alarm_id: int, body: OverlayIn, user: CurrentUser = Depends(current_user),
                      session: Session = Depends(get_session)):
    session.get(AlarmEvent, alarm_id) or _404()
    return _apply_overlay(session, "alarm", str(alarm_id), body, user)


# -- site comments (alarm comments live with the alarm routes) ------------------------------
class CommentIn(BaseModel):
    text: str = Field(min_length=1, max_length=10000)


@router.get("/sites/{site_id}/comments")
def list_site_comments(site_id: str, session: Session = Depends(get_session)):
    rows = session.scalars(select(SiteComment).where(SiteComment.site_id == site_id).order_by(SiteComment.id)).all()
    return [{"id": c.id, "text": c.text, "author": c.author, "created_at": c.created_at} for c in rows]


@router.post("/sites/{site_id}/comments", status_code=201)
def add_site_comment(site_id: str, body: CommentIn, user: CurrentUser = Depends(current_user),
                     session: Session = Depends(get_session)):
    session.get(Site, site_id) or _404()
    if not body.text.strip():
        raise HTTPException(422, "Comment cannot be blank")
    c = SiteComment(site_id=site_id, text=body.text.strip(), author=_who(user))
    session.add(c)
    session.commit()
    return {"id": c.id, "text": c.text, "author": c.author, "created_at": c.created_at}


# -- mutes ----------------------------------------------------------------------------------
class MuteIn(BaseModel):
    fingerprint: str = Field(min_length=3, max_length=600)
    mode: str = Field(pattern="^(until_clear|until|permanent)$")
    until: datetime | None = None
    hours: int | None = Field(default=None, ge=1, le=24 * 366)
    reason: str = Field(default="", max_length=2000)
    title: str = Field(default="", max_length=300)
    site_id: str | None = Field(default=None, max_length=420)


@router.get("/mutes")
def list_mutes(session: Session = Depends(get_session)):
    return [mute_dict(m) for m in session.scalars(select(Mute).order_by(Mute.created_at.desc())).all()]


@router.post("/mutes", status_code=201)
def create_mute(body: MuteIn, user: CurrentUser = Depends(require("configure")), session: Session = Depends(get_session)):
    if body.fingerprint.count("|") != 2 or body.fingerprint.replace("*", "").replace("|", "").strip() == "":
        raise HTTPException(422, "That isn't an issue fingerprint")
    until = body.until
    if body.mode == "until":
        if body.hours:
            until = datetime.now(timezone.utc) + timedelta(hours=body.hours)
        if until is None:
            raise HTTPException(422, "Say until when")
        until = until if until.tzinfo else until.replace(tzinfo=timezone.utc)
        if until <= datetime.now(timezone.utc):
            raise HTTPException(422, "That time has already passed")
    m = session.scalars(select(Mute).where(Mute.fingerprint == body.fingerprint)).first() or Mute(fingerprint=body.fingerprint)
    m.mode, m.until = body.mode, until if body.mode == "until" else None
    m.reason, m.title, m.site_id = body.reason.strip() or None, body.title.strip() or None, body.site_id
    m.created_by, m.created_at = _who(user), utcnow()
    # "Until it clears" starts from now: the alarm's current episode, or the state as it is.
    m.last_active_at = utcnow() if body.mode == "until_clear" else None
    session.add(m)
    session.commit()
    return mute_dict(m)


@router.delete("/mutes/{mute_id}", status_code=204, dependencies=[Depends(require("configure"))])
def delete_mute(mute_id: int, session: Session = Depends(get_session)):
    m = session.get(Mute, mute_id) or _404()
    session.delete(m)
    session.commit()


# -- alarm rules and alarm types -------------------------------------------------------------
class AlarmRuleIn(BaseModel):
    match_key: str = Field(min_length=1, max_length=300)
    display_name: str = Field(default="", max_length=300)
    severity: str = Field(default="", pattern="^(|critical|warning|info)$")
    description: str = Field(default="", max_length=20000)
    visible_fields: list[str] = Field(default_factory=list, max_length=30)
    site_param: str = Field(default="", max_length=200)
    device_param: str = Field(default="", max_length=200)


@router.get("/alarm-types")
def alarm_types(session: Session = Depends(get_session)):
    """Every alarm type the hub has received, with its rule (if any) and the payload fields its
    latest alarm carries, for the rule editor."""
    layer = load_layer(session, with_sites=False)
    rows = session.execute(
        select(AlarmEvent.alarm_name, AlarmEvent.event_key, func.count(), func.max(AlarmEvent.id),
               func.sum(case((AlarmEvent.site_id.is_(None), 1), else_=0)))
        .group_by(AlarmEvent.alarm_name, AlarmEvent.event_key)
    ).all()
    merged: dict[str, dict] = {}
    for name, key, count, last_id, unlocated in rows:
        type_key = alarm_type_key(name, key)
        t = merged.setdefault(type_key, {"type_key": type_key, "name": name or key, "event_key": key, "count": 0,
                                         "unlocated": 0, "last_id": 0})
        t["count"] += count
        t["unlocated"] += int(unlocated or 0)
        if last_id > t["last_id"]:
            t["last_id"], t["name"], t["event_key"] = last_id, name or key, key
    out = []
    for t in sorted(merged.values(), key=lambda t: -t["last_id"]):
        last = session.get(AlarmEvent, t["last_id"])
        rule = layer.rules.get(t["type_key"])
        out.append({**t, "last_received_at": last.received_at if last else None,
                    "params": param_names(last.raw) if last else [], "rule": rule_dict(rule) if rule else None})
    # Rules for types not (or no longer) in the log stay editable.
    seen = {t["type_key"] for t in out}
    for key, rule in layer.rules.items():
        if key not in seen:
            out.append({"type_key": key, "name": rule.display_name or key, "event_key": None, "count": 0, "unlocated": 0,
                        "last_id": None, "last_received_at": None, "params": [], "rule": rule_dict(rule)})
    return {"types": out, "fields": [{"key": k, "label": v} for k, v in STANDARD_FIELDS.items()],
            "default_fields": DEFAULT_FIELDS, "severities": list(SEVERITIES), "mute_modes": list(MUTE_MODES)}


@router.put("/alarm-rules")
def save_alarm_rule(body: AlarmRuleIn, user: CurrentUser = Depends(require("configure")),
                    session: Session = Depends(get_session)):
    """Create or replace the rule for one alarm type, then locate that type's unlocated alarms again."""
    key = alarm_type_key(body.match_key, None)
    for f in body.visible_fields:
        if f not in STANDARD_FIELDS and not (f.startswith("param:") and len(f) > 6):
            raise HTTPException(422, f"Unknown field {f!r}")
    rule = session.scalars(select(AlarmRule).where(AlarmRule.match_key == key)).first() or AlarmRule(match_key=key)
    rule.display_name = body.display_name.strip() or None
    rule.severity = body.severity or None
    rule.description = body.description.strip() or None
    rule.visible_fields = list(dict.fromkeys(body.visible_fields))
    rule.site_param = body.site_param.strip() or None
    rule.device_param = body.device_param.strip() or None
    rule.updated_by, rule.updated_at = _who(user), utcnow()
    session.add(rule)
    session.commit()
    located = _relocate(session, key)
    return {**rule_dict(rule), "located": located, "labels": {f: field_label(f) for f in rule.visible_fields}}


@router.delete("/alarm-rules/{rule_id}", status_code=204, dependencies=[Depends(require("configure"))])
def delete_alarm_rule(rule_id: int, session: Session = Depends(get_session)):
    rule = session.get(AlarmRule, rule_id) or _404()
    session.delete(rule)
    session.commit()


@router.post("/alarms/relocate", dependencies=[Depends(require("configure"))])
def relocate_alarms(session: Session = Depends(get_session)):
    """Try again to find the site of every alarm that has none (e.g. after the inventory was
    first polled, or a console was renamed). Only empty site columns are filled."""
    return {"located": _relocate(session, None)}


def _relocate(session: Session, type_key: str | None) -> int:
    layer = load_layer(session, with_sites=False)
    q = select(AlarmEvent).where(AlarmEvent.site_id.is_(None)).order_by(AlarmEvent.id.desc()).limit(5000)
    n = 0
    for a in session.scalars(q).all():
        if type_key is not None and alarm_type_key(a.alarm_name, a.event_key) != type_key:
            continue
        resolve_location(session, a, layer.rule_for(a.alarm_name, a.event_key))
        n += a.site_id is not None
    session.commit()
    return n


def _404():
    raise HTTPException(404)
