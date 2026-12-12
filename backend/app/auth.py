"""Optional HTTP Basic sign-in for the whole hub, except webhook intake and the health check."""
import base64
import secrets

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from .config import get_settings

OPEN_PREFIXES = ("/api/webhooks/", "/api/health")


def authorised(header: str | None, username: str, password: str) -> bool:
    if not header or not header.lower().startswith("basic "):
        return False
    try:
        user, _, pw = base64.b64decode(header[6:]).decode().partition(":")
    except (ValueError, UnicodeDecodeError):
        return False
    # Non-short-circuiting & so both comparisons always run.
    return secrets.compare_digest(user.encode(), username.encode()) & secrets.compare_digest(pw.encode(), password.encode())


class BasicAuthMiddleware:
    """Pure ASGI middleware, so streamed responses (the live alarm feed) pass through untouched."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        s = get_settings()
        if scope["type"] != "http" or not s.hub_password or scope["path"].startswith(OPEN_PREFIXES):
            return await self.app(scope, receive, send)
        if authorised(Headers(scope=scope).get("authorization"), s.hub_username, s.hub_password):
            return await self.app(scope, receive, send)
        response = JSONResponse(
            {"detail": "Sign in required"}, status_code=401, headers={"WWW-Authenticate": 'Basic realm="UniFi Monitoring Hub"'}
        )
        await response(scope, receive, send)
