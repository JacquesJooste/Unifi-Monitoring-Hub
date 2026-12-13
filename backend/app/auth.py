"""Hub sign-in: user accounts with roles, cookie sessions for the web app and HTTP Basic for scripts.

Everything under /api needs a signed-in user, except webhook intake (authenticated by the URL
token), the health check and the sign-in endpoints themselves. The web app's own files are open
so the browser can show the sign-in page; they hold no data.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import secrets
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import anyio
from fastapi import HTTPException, Request
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session
from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from .config import get_settings
from .db import SessionLocal
from .models import Role, User, UserSession, utcnow

log = logging.getLogger(__name__)

# What a role can be allowed to do beyond the everyday screens (monitor, alarms, dashboards,
# AI assistant and cases), which every signed-in user has.
PERMISSIONS = {
    "configure": "Configuration: UniFi accounts, monitored sites, the alarm webhook and AI agents",
    "grafana": "Grafana: links to the Grafana dashboards",
    "admin": "Administration: hub settings, users and roles",
}
ADMIN_ROLE = "Administrator"
BUILTIN_ROLES = [
    (ADMIN_ROLE, "Full access, including users, roles and hub settings.", list(PERMISSIONS)),
    ("Operator", "Day-to-day monitoring plus UniFi configuration and Grafana.", ["configure", "grafana"]),
    ("Viewer", "Monitoring, alarms, dashboards, AI assistant and cases.", []),
]

COOKIE = "hub_session"
SESSION_DAYS = 14
OPEN_PREFIXES = ("/api/webhooks/", "/api/health", "/api/auth/status", "/api/auth/login", "/api/auth/setup")
PROTECTED_PAGES = ("/docs", "/redoc", "/openapi.json")
MIN_PASSWORD = 8


@dataclass(frozen=True)
class CurrentUser:
    id: int
    username: str
    display_name: str
    role: str
    permissions: frozenset[str] = field(default_factory=frozenset)

    def can(self, permission: str) -> bool:
        return permission in self.permissions

    def public(self) -> dict:
        return {"id": self.id, "username": self.username, "display_name": self.display_name or self.username,
                "role": self.role, "permissions": sorted(self.permissions)}


# -- passwords ---------------------------------------------------------------------
_N, _R, _P = 2**14, 8, 1


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=32)
    return f"scrypt${_N}${_R}${_P}${base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, n, r, p, salt, digest = stored.split("$")
        if algo != "scrypt":
            return False
        expected = base64.b64decode(digest)
        actual = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p),
                                dklen=len(expected))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual, expected)


# Verified against when the username doesn't exist, so a wrong name takes as long as a wrong password.
_DUMMY_HASH = hash_password(secrets.token_hex(8))


def check_password_rules(password: str) -> None:
    if len(password) < MIN_PASSWORD:
        raise HTTPException(422, f"Passwords need at least {MIN_PASSWORD} characters")


# -- users and roles -----------------------------------------------------------------
def current_user_for(session: Session, user: User) -> CurrentUser | None:
    if not user.is_active:
        return None
    role = session.get(Role, user.role_id)
    perms = frozenset(p for p in (role.permissions if role else []) if p in PERMISSIONS)
    return CurrentUser(user.id, user.username, user.display_name, role.name if role else "", perms)


def authenticate(session: Session, username: str, password: str) -> User | None:
    user = session.scalars(select(User).where(func.lower(User.username) == username.strip().lower())).first()
    ok = verify_password(password, user.password_hash if user else _DUMMY_HASH)
    return user if ok and user and user.is_active else None


def seed_roles(session: Session) -> None:
    """Create the built-in roles; the Administrator role always keeps every permission."""
    for name, description, perms in BUILTIN_ROLES:
        role = session.scalars(select(Role).where(Role.name == name)).first()
        if role is None:
            session.add(Role(name=name, description=description, permissions=perms, builtin=True))
        elif name == ADMIN_ROLE:
            role.permissions, role.builtin = list(PERMISSIONS), True
    session.commit()


def seed_first_admin(session: Session) -> None:
    """On a fresh install, turn HUB_USERNAME / HUB_PASSWORD into the first administrator.

    With no password set, the web app asks whoever opens it first to create the administrator.
    """
    s = get_settings()
    if session.scalar(select(func.count()).select_from(User)) or not s.hub_password:
        return
    role = session.scalars(select(Role).where(Role.name == ADMIN_ROLE)).one()
    session.add(User(username=s.hub_username.strip() or "admin", display_name="Administrator",
                     password_hash=hash_password(s.hub_password), role_id=role.id))
    session.commit()
    log.info("created the first administrator, %r, from HUB_USERNAME/HUB_PASSWORD", s.hub_username)


def needs_setup(session: Session) -> bool:
    return not session.scalar(select(func.count()).select_from(User))


def active_admins(session: Session, exclude_user: int | None = None) -> int:
    admin_roles = [r.id for r in session.scalars(select(Role)).all() if "admin" in (r.permissions or [])]
    q = select(func.count()).select_from(User).where(User.is_active.is_(True), User.role_id.in_(admin_roles))
    if exclude_user is not None:
        q = q.where(User.id != exclude_user)
    return session.scalar(q) or 0


def lock_admin_state(session: Session) -> None:
    """Serialize setup and transactions that can remove the last active administrator.

    Updating the stable built-in Administrator row to its existing primary key takes a
    row lock on PostgreSQL and a write lock on SQLite, without changing stored data.
    """
    session.execute(
        update(Role).where(Role.name == ADMIN_ROLE).values(id=Role.id)
        .execution_options(synchronize_session=False)
    )


# -- sessions ------------------------------------------------------------------------
def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def start_session(session: Session, user: User) -> tuple[str, datetime]:
    token = secrets.token_urlsafe(32)
    expires = utcnow() + timedelta(days=SESSION_DAYS)
    session.add(UserSession(token_hash=_token_hash(token), user_id=user.id, expires_at=expires))
    user.last_login_at = utcnow()
    # Housekeeping: drop this user's expired sessions.
    for old in session.scalars(select(UserSession).where(UserSession.user_id == user.id)).all():
        if _aware(old.expires_at) < utcnow():
            session.delete(old)
    session.commit()
    return token, expires


def end_session(session: Session, token: str | None) -> None:
    if token:
        row = session.scalars(select(UserSession).where(UserSession.token_hash == _token_hash(token))).first()
        if row:
            session.delete(row)
            session.commit()


def end_user_sessions(session: Session, user_id: int, keep_token: str | None = None) -> None:
    keep = _token_hash(keep_token) if keep_token else None
    for row in session.scalars(select(UserSession).where(UserSession.user_id == user_id)).all():
        if row.token_hash != keep:
            session.delete(row)


def user_from_token(session: Session, token: str) -> CurrentUser | None:
    row = session.scalars(select(UserSession).where(UserSession.token_hash == _token_hash(token))).first()
    if row is None:
        return None
    now = utcnow()
    if _aware(row.expires_at) < now:
        session.delete(row)
        session.commit()
        return None
    # Sliding expiry, written at most once a day.
    if _aware(row.expires_at) - now < timedelta(days=SESSION_DAYS - 1):
        row.expires_at = now + timedelta(days=SESSION_DAYS)
        session.commit()
    user = session.get(User, row.user_id)
    return current_user_for(session, user) if user else None


def set_session_cookie(response, request: Request, token: str, expires: datetime) -> None:
    secure = request.url.scheme == "https"
    response.set_cookie(COOKIE, token, max_age=int((expires - utcnow()).total_seconds()), httponly=True,
                        samesite="lax", secure=secure, path="/")


# -- sign-in throttling ----------------------------------------------------------------
_FAILURES: dict[str, deque] = defaultdict(deque)
MAX_FAILURES, FAILURE_WINDOW = 10, 600


def throttled(key: str) -> bool:
    q, now = _FAILURES[key], time.monotonic()
    while q and now - q[0] > FAILURE_WINDOW:
        q.popleft()
    return len(q) >= MAX_FAILURES


def record_failure(key: str) -> None:
    _FAILURES[key].append(time.monotonic())


def clear_failures(key: str) -> None:
    _FAILURES.pop(key, None)


# -- request handling ------------------------------------------------------------------
def _resolve(headers: Headers, client_ip: str) -> CurrentUser | None:
    with SessionLocal() as session:
        token = _cookie(headers.get("cookie"))
        if token:
            user = user_from_token(session, token)
            if user:
                return user
        auth = headers.get("authorization") or ""
        if auth.lower().startswith("basic "):
            try:
                username, _, password = base64.b64decode(auth[6:]).decode().partition(":")
            except (ValueError, UnicodeDecodeError):
                return None
            key = f"basic:{client_ip}"
            if throttled(key):
                return None
            user = authenticate(session, username, password)
            if user is None:
                record_failure(key)
                return None
            return current_user_for(session, user)
    return None


def _cookie(header: str | None) -> str | None:
    for part in (header or "").split(";"):
        name, _, value = part.strip().partition("=")
        if name == COOKIE and value:
            return value
    return None


class AuthMiddleware:
    """Pure ASGI middleware, so streamed responses (the live alarm feed) pass through untouched."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path = scope["path"]
        protected = (path.startswith("/api/") and not path.startswith(OPEN_PREFIXES)) or path.startswith(PROTECTED_PAGES)
        needs_user = protected or path.startswith("/api/auth/")
        user = None
        if needs_user:
            headers = Headers(scope=scope)
            client_ip = (scope.get("client") or ("?",))[0]
            user = await anyio.to_thread.run_sync(_resolve, headers, client_ip)
        scope.setdefault("state", {})["user"] = user
        if protected and user is None:
            response = JSONResponse({"detail": "Sign in required"}, status_code=401)
            return await response(scope, receive, send)
        return await self.app(scope, receive, send)


def current_user(request: Request) -> CurrentUser:
    user = getattr(request.state, "user", None)
    if user is None:
        raise HTTPException(401, "Sign in required")
    return user


def require(permission: str):
    """Route dependency: the signed-in user's role must grant ``permission``."""

    def check(request: Request) -> CurrentUser:
        user = current_user(request)
        if not user.can(permission):
            raise HTTPException(403, f"Your role doesn't allow this ({PERMISSIONS[permission].split(':')[0]})")
        return user

    return check
