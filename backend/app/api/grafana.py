"""Grafana dashboards on the hub's Dashboards page (see ``app.grafana`` for how they are chosen)."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import grafana
from ..auth import CurrentUser, require
from ..db import get_session
from ..models import GrafanaLink

router = APIRouter(prefix="/api/grafana", dependencies=[Depends(require("grafana"))])


def _status(error: str | None = None) -> dict:
    return {"ok": error is None, "error": error, "public_url": grafana.public_url(), "api_url": grafana.api_url(),
            "auth": grafana.auth_mode(), "tag": grafana.HUB_TAG, "site_variable_sql": grafana.SITE_VARIABLE_SQL}


@router.get("/dashboards")
def grafana_dashboards(session: Session = Depends(get_session)):
    """Every Grafana dashboard, each marked with whether (and why) the hub shows it.

    If Grafana can't be reached, pinned dashboards are still returned from the hub's own list so
    the Dashboards page keeps its links."""
    pins = {p.uid: p for p in session.scalars(select(GrafanaLink).order_by(GrafanaLink.added_at)).all()}
    try:
        found = grafana.list_dashboards()
        error = None
    except grafana.GrafanaError as exc:
        found, error = [], str(exc)
    out, seen = [], set()
    for d in found:
        seen.add(d["uid"])
        pin = pins.get(d["uid"])
        out.append({**d, "pinned": pin is not None, "shown": d["tagged"] or pin is not None,
                    "shown_because": "tag" if d["tagged"] else ("pin" if pin else None)})
    for uid, pin in pins.items():
        if uid not in seen:
            # Pinned, but Grafana didn't list it: unreachable, or deleted in Grafana.
            out.append({"uid": uid, "title": pin.title, "path": f"/d/{uid}", "folder": "", "tags": [], "tagged": False,
                        "pinned": True, "shown": True, "shown_because": "pin", "missing": error is None})
    out.sort(key=lambda d: (not d["shown"], d["title"].lower()))
    return {"status": _status(error), "dashboards": out}


class PinIn(BaseModel):
    uid: str = Field(min_length=1, max_length=100)
    title: str = Field(min_length=1, max_length=300)


@router.post("/pins", status_code=201)
def pin_dashboard(body: PinIn, user: CurrentUser = Depends(require("grafana")), session: Session = Depends(get_session)):
    link = session.scalars(select(GrafanaLink).where(GrafanaLink.uid == body.uid)).first()
    if link is None:
        session.add(GrafanaLink(uid=body.uid, title=body.title, added_by=user.display_name or user.username))
    else:
        link.title = body.title
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
    return {"uid": body.uid, "pinned": True}


@router.delete("/pins/{uid}", status_code=204)
def unpin_dashboard(uid: str, session: Session = Depends(get_session)):
    link = session.scalars(select(GrafanaLink).where(GrafanaLink.uid == uid)).first()
    if link is not None:
        session.delete(link)
        session.commit()


class StarterIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)


@router.post("/starter", status_code=201)
def create_starter(body: StarterIn):
    """Create a new Grafana dashboard that is already tagged ``hub`` and wired to the hub's data
    (data source, site picker, two example panels), then open it in Grafana to build on."""
    try:
        return grafana.create_starter(body.title.strip())
    except grafana.GrafanaError as exc:
        raise HTTPException(502, str(exc))
