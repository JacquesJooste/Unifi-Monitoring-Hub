"""Sign-in, users, roles and hub settings."""
from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import runtime
from ..auth import (ADMIN_ROLE, COOKIE, MIN_PASSWORD, PERMISSIONS, CurrentUser, active_admins, authenticate,
                    check_password_rules, clear_failures, current_user, current_user_for, end_session, end_user_sessions,
                    hash_password, lock_admin_state, needs_setup, record_failure, require, set_session_cookie, start_session, throttled,
                    verify_password)
from ..db import get_session
from ..models import Role, User

router = APIRouter(prefix="/api")
USERNAME = re.compile(r"^[A-Za-z0-9._@-]{2,100}$")


# -- sign-in ---------------------------------------------------------------------------
class LoginIn(BaseModel):
    username: str = Field(max_length=100)
    password: str = Field(max_length=500)


class SetupIn(LoginIn):
    display_name: str = Field(default="", max_length=200)


@router.get("/auth/status")
def auth_status(request: Request, session: Session = Depends(get_session)):
    """Open: tells the web app whether to show sign-in, first-run setup or the hub."""
    user: CurrentUser | None = request.state.user
    return {"needs_setup": needs_setup(session), "user": user.public() if user else None,
            "min_password": MIN_PASSWORD}


def _client_key(request: Request) -> str:
    return f"login:{request.client.host if request.client else '?'}"


@router.post("/auth/login")
def login(body: LoginIn, request: Request, response: Response, session: Session = Depends(get_session)):
    key = _client_key(request)
    if throttled(key):
        raise HTTPException(429, "Too many failed sign-ins. Wait ten minutes and try again.")
    user = authenticate(session, body.username, body.password)
    if user is None:
        record_failure(key)
        raise HTTPException(401, "Wrong username or password, or the account is disabled")
    clear_failures(key)
    token, expires = start_session(session, user)
    set_session_cookie(response, request, token, expires)
    return {"user": current_user_for(session, user).public()}


@router.post("/auth/setup", status_code=201)
def first_run_setup(body: SetupIn, request: Request, response: Response, session: Session = Depends(get_session)):
    """Create the first administrator. Only possible while the hub has no users at all."""
    lock_admin_state(session)
    if not needs_setup(session):
        raise HTTPException(409, "The hub already has users; sign in instead")
    _check_username(body.username)
    check_password_rules(body.password)
    role = session.scalars(select(Role).where(Role.name == ADMIN_ROLE)).one()
    user = User(username=body.username.strip(), display_name=body.display_name.strip(),
                password_hash=hash_password(body.password), role_id=role.id)
    session.add(user)
    session.commit()
    token, expires = start_session(session, user)
    set_session_cookie(response, request, token, expires)
    return {"user": current_user_for(session, user).public()}


@router.post("/auth/logout", status_code=204)
def logout(request: Request, response: Response, session: Session = Depends(get_session)):
    end_session(session, request.cookies.get(COOKIE))
    response.delete_cookie(COOKIE, path="/")


@router.get("/auth/me")
def me(user: CurrentUser = Depends(current_user)):
    return user.public()


class PasswordIn(BaseModel):
    current_password: str = Field(max_length=500)
    new_password: str = Field(max_length=500)


@router.post("/auth/password", status_code=204)
def change_own_password(body: PasswordIn, request: Request, user: CurrentUser = Depends(current_user),
                        session: Session = Depends(get_session)):
    row = session.get(User, user.id)
    if not row or not verify_password(body.current_password, row.password_hash):
        raise HTTPException(422, "Your current password is wrong")
    check_password_rules(body.new_password)
    row.password_hash = hash_password(body.new_password)
    # Sign out other browsers; keep this one.
    end_user_sessions(session, row.id, keep_token=request.cookies.get(COOKIE))
    session.commit()


# -- users -----------------------------------------------------------------------------
def _check_username(name: str) -> None:
    if not USERNAME.match(name.strip()):
        raise HTTPException(422, "Usernames are 2 to 100 letters, digits or . _ @ -")


def _user_out(session: Session, u: User) -> dict:
    role = session.get(Role, u.role_id)
    return {"id": u.id, "username": u.username, "display_name": u.display_name, "role_id": u.role_id,
            "role": role.name if role else None, "is_active": u.is_active, "created_at": u.created_at,
            "last_login_at": u.last_login_at}


class UserIn(BaseModel):
    username: str = Field(max_length=100)
    display_name: str = Field(default="", max_length=200)
    password: str = Field(max_length=500)
    role_id: int
    is_active: bool = True


class UserPatch(BaseModel):
    display_name: str | None = Field(default=None, max_length=200)
    password: str | None = Field(default=None, max_length=500)
    role_id: int | None = None
    is_active: bool | None = None


@router.get("/users", dependencies=[Depends(require("admin"))])
def list_users(session: Session = Depends(get_session)):
    return [_user_out(session, u) for u in session.scalars(select(User).order_by(func.lower(User.username))).all()]


@router.post("/users", status_code=201, dependencies=[Depends(require("admin"))])
def create_user(body: UserIn, session: Session = Depends(get_session)):
    _check_username(body.username)
    check_password_rules(body.password)
    if not session.get(Role, body.role_id):
        raise HTTPException(422, "Unknown role")
    if session.scalars(select(User).where(func.lower(User.username) == body.username.strip().lower())).first():
        raise HTTPException(409, "That username is taken")
    u = User(username=body.username.strip(), display_name=body.display_name.strip(),
             password_hash=hash_password(body.password), role_id=body.role_id, is_active=body.is_active)
    session.add(u)
    session.commit()
    return _user_out(session, u)


@router.patch("/users/{user_id}")
def update_user(user_id: int, body: UserPatch, me: CurrentUser = Depends(require("admin")),
                session: Session = Depends(get_session)):
    lock_admin_state(session)
    u = session.get(User, user_id) or _404()
    if body.role_id is not None and not session.get(Role, body.role_id):
        raise HTTPException(422, "Unknown role")
    losing_admin = (body.is_active is False) or (
        body.role_id is not None and "admin" not in (session.get(Role, body.role_id).permissions or []))
    if losing_admin and not active_admins(session, exclude_user=u.id):
        raise HTTPException(409, "This is the last active administrator; make someone else an administrator first")
    if body.display_name is not None:
        u.display_name = body.display_name.strip()
    if body.role_id is not None:
        u.role_id = body.role_id
    if body.is_active is not None:
        u.is_active = body.is_active
        if not body.is_active:
            end_user_sessions(session, u.id)
    if body.password:
        check_password_rules(body.password)
        u.password_hash = hash_password(body.password)
        end_user_sessions(session, u.id)
    session.commit()
    return _user_out(session, u)


@router.delete("/users/{user_id}", status_code=204)
def delete_user(user_id: int, me: CurrentUser = Depends(require("admin")), session: Session = Depends(get_session)):
    lock_admin_state(session)
    u = session.get(User, user_id) or _404()
    if u.id == me.id:
        raise HTTPException(409, "You can't delete your own account")
    if not active_admins(session, exclude_user=u.id):
        raise HTTPException(409, "This is the last active administrator")
    end_user_sessions(session, u.id)
    session.delete(u)
    session.commit()


# -- roles -----------------------------------------------------------------------------
class RoleIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=1000)
    permissions: list[str] = Field(default_factory=list)


def _role_out(session: Session, r: Role) -> dict:
    users = session.scalar(select(func.count()).select_from(User).where(User.role_id == r.id))
    return {"id": r.id, "name": r.name, "description": r.description, "permissions": r.permissions,
            "builtin": r.builtin, "locked": r.name == ADMIN_ROLE, "users": users}


def _check_role(session: Session, body: RoleIn, role_id: int | None = None) -> None:
    unknown = set(body.permissions) - set(PERMISSIONS)
    if unknown:
        raise HTTPException(422, f"Unknown permissions: {', '.join(sorted(unknown))}")
    clash = session.scalars(select(Role).where(func.lower(Role.name) == body.name.strip().lower())).first()
    if clash and clash.id != role_id:
        raise HTTPException(409, "A role with that name exists")


@router.get("/roles", dependencies=[Depends(require("admin"))])
def list_roles(session: Session = Depends(get_session)):
    roles = session.scalars(select(Role).order_by(Role.builtin.desc(), Role.id)).all()
    return {"roles": [_role_out(session, r) for r in roles], "permissions": PERMISSIONS}


@router.post("/roles", status_code=201, dependencies=[Depends(require("admin"))])
def create_role(body: RoleIn, session: Session = Depends(get_session)):
    _check_role(session, body)
    r = Role(name=body.name.strip(), description=body.description.strip(), permissions=sorted(set(body.permissions)))
    session.add(r)
    session.commit()
    return _role_out(session, r)


@router.put("/roles/{role_id}", dependencies=[Depends(require("admin"))])
def update_role(role_id: int, body: RoleIn, session: Session = Depends(get_session)):
    lock_admin_state(session)
    r = session.get(Role, role_id) or _404()
    if r.name == ADMIN_ROLE:
        raise HTTPException(409, "The Administrator role always has every permission and can't be changed")
    _check_role(session, body, role_id)
    r.name, r.description, r.permissions = body.name.strip(), body.description.strip(), sorted(set(body.permissions))
    session.flush()
    if not active_admins(session):
        session.rollback()
        raise HTTPException(409, "That would leave the hub without an active administrator")
    session.commit()
    return _role_out(session, r)


@router.delete("/roles/{role_id}", status_code=204, dependencies=[Depends(require("admin"))])
def delete_role(role_id: int, session: Session = Depends(get_session)):
    r = session.get(Role, role_id) or _404()
    if r.builtin:
        raise HTTPException(409, "Built-in roles can't be deleted")
    if session.scalar(select(func.count()).select_from(User).where(User.role_id == r.id)):
        raise HTTPException(409, "Move this role's users to another role first")
    session.delete(r)
    session.commit()


# -- hub settings ------------------------------------------------------------------------
class SettingsIn(BaseModel):
    values: dict[str, str | int | None] = Field(default_factory=dict)
    reset: list[str] = Field(default_factory=list)


@router.get("/admin/settings", dependencies=[Depends(require("admin"))])
def get_hub_settings(session: Session = Depends(get_session)):
    return runtime.describe(session)


@router.put("/admin/settings")
def put_hub_settings(body: SettingsIn, me: CurrentUser = Depends(require("admin")),
                     session: Session = Depends(get_session)):
    changed = runtime.update(session, body.values, body.reset, me.username)
    return {**runtime.describe(session), "changed": sorted(changed)}


def _404():
    raise HTTPException(404)
