"""HTTP hardening for the web app (NFR-03, TC-29; OWASP ASVS 4.0 level 1).

- Session fixation (ASVS 3.2.1): the session cookie gets a new ID at sign-in and at sign-out. Sign-in happens over
  NiceGUI's websocket, which can't set cookies, so the page hands the browser a one-time ticket and sends it to
  /auth/complete, an ordinary HTTP request that swaps the session ID and sets the new cookie.
- Cookie attributes (ASVS 3.4): HttpOnly (Starlette's default), SameSite=Lax, Secure in production, 12 h at most.
- Security headers on every response: CSP, no framing, no MIME sniffing, no referrer, HSTS in production.
"""

from __future__ import annotations

import secrets
import threading
import time
import uuid
from dataclasses import dataclass
from typing import Any

from nicegui import app
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response

TICKET_SECONDS = 30
SESSION_MAX_AGE = 12 * 60 * 60
SESSION_COOKIE = "mii_session"

# NiceGUI renders with Vue templates compiled in the browser, so scripts need 'unsafe-eval' and inline handlers.
# Everything is still limited to this origin: no CDNs, fonts are served from /static.
CSP = "; ".join(
    [
        "default-src 'self'",
        "script-src 'self' 'unsafe-inline' 'unsafe-eval'",
        "style-src 'self' 'unsafe-inline'",
        "img-src 'self' data: blob:",
        "font-src 'self' data:",
        "connect-src 'self' ws: wss:",
        "object-src 'none'",
        "base-uri 'self'",
        "form-action 'self'",
        "frame-ancestors 'none'",
    ]
)


def headers(production: bool) -> dict[str, str]:
    h = {
        "Content-Security-Policy": CSP,
        "X-Frame-Options": "DENY",
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "no-referrer",
        "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
        "Cross-Origin-Opener-Policy": "same-origin",
    }
    if production:
        h["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return h


class SecurityHeaders(BaseHTTPMiddleware):
    def __init__(self, app: Any, production: bool = False) -> None:
        super().__init__(app)
        self.production = production
        self.headers = headers(production)

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        if self.production and request.headers.get("x-forwarded-proto") == "http":
            # Heroku's router ends TLS and says how the browser came in; plain http never reaches a page
            response: Response = RedirectResponse(str(request.url.replace(scheme="https")), status_code=308)
        else:
            response = await call_next(request)
        for k, v in self.headers.items():
            response.headers.setdefault(k, v)
        return response


def cookie_options(production: bool) -> dict[str, Any]:
    """Passed to ui.run(session_middleware_kwargs=...)."""
    return {
        "session_cookie": SESSION_COOKIE,
        "max_age": SESSION_MAX_AGE,
        "same_site": "lax",
        "https_only": production,
    }


# ---------------------------------------------------------------- one-time sign-in tickets
@dataclass(frozen=True)
class Ticket:
    session_id: str  # the browser session that signed in; the ticket is useless from any other browser
    data: dict[str, Any]
    expires: float


_tickets: dict[str, Ticket] = {}
_lock = threading.Lock()


def issue(session_id: str, data: dict[str, Any], *, now: float | None = None) -> str:
    t = time.monotonic() if now is None else now
    token = secrets.token_urlsafe(32)
    with _lock:
        for k in [k for k, v in _tickets.items() if v.expires < t]:
            del _tickets[k]
        _tickets[token] = Ticket(session_id, dict(data), t + TICKET_SECONDS)
    return token


def redeem(token: str, session_id: str, *, now: float | None = None) -> dict[str, Any] | None:
    """The ticket's data if it is valid for this browser session; a ticket works once."""
    t = time.monotonic() if now is None else now
    with _lock:
        ticket = _tickets.pop(token, None)
    if ticket is None or ticket.expires < t or not secrets.compare_digest(ticket.session_id, session_id):
        return None
    return ticket.data


def current_request() -> Request:
    """The HTTP request behind the current page, also inside its websocket event handlers."""
    from nicegui.storage import request_contextvar

    request = request_contextvar.get()
    if request is None:
        raise RuntimeError("no request for this page")
    return request


def session_id(request: Request) -> str:
    return str(request.session.get("id", ""))


async def rotate(request: Request, data: dict[str, Any] | None = None) -> str:
    """Give this browser a new session ID, move to fresh server-side storage and drop the old one."""
    storage = app.storage
    old = session_id(request)
    new = str(uuid.uuid4())
    await storage._create_user_storage(new)  # noqa: SLF001  NiceGUI has no public API for this
    fresh = storage._users[new]  # noqa: SLF001
    fresh.clear()
    if data:
        fresh.update(data)
    request.session["id"] = new
    stale = storage._users.get(old)  # noqa: SLF001
    if stale is not None:
        stale.clear()
    return new
