"""NiceGUI web app: `python -m mii.web` (Heroku web process).

Sprint 1: sign-in (W1), role-based access to every screen (FR-02), 15-minute idle lock and account lockout
(FR-03), and an audit row for every sign-in, sign-out, lock and refused access (FR-20).
Sprint 6: the session ID is rotated at sign-in and sign-out, and every response carries security headers
(see security.py).
"""

from __future__ import annotations

import io
import os
import secrets
import uuid
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

from fastapi import HTTPException, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from nicegui import app, ui
from PIL import Image

from mii import __version__, jobs, observability
from mii.db.models import CaseImage, Report
from mii.db.session import session_scope
from mii.domain.access import HOME, Role, Screen, allowed
from mii.domain.audit import Action
from mii.domain.session_policy import IDLE_MINUTES
from mii.services import analysis, audit, display, worklist
from mii.services.auth import authenticate, get_user, session_role
from mii.services.storage import image_store
from mii.settings import Settings
from mii.web import (
    admin_page,
    guard,
    history_page,
    intake,
    model_card_page,
    models_page,
    reading,
    report_page,
    security,
    worklist_page,
)
from mii.web.theme import CSS, T

STATIC = Path(__file__).parent / "static"  # self-hosted font, so no page loads anything from another site
PRIVATE = {"Cache-Control": "no-store"}  # mammograms are never cached by the browser or a proxy
DISCLAIMER = "For clinical decision support only. Not a diagnosis. Uses pseudonymised patient codes."
ROLE_LABEL = {
    Role.TECHNOLOGIST: "Radiologic technologist",
    Role.RADIOLOGIST: "Radiologist",
    Role.ADMINISTRATOR: "Administrator",
    Role.MODEL_DEVELOPER: "Model developer",
}
NAV = [
    (Screen.WORKLIST, "Worklist"),
    (Screen.REGISTER_CASE, "New case"),
    (Screen.HISTORY, "History"),
    (Screen.MODEL_CARD, "Model card"),
    (Screen.MODEL_ADMIN, "Model versions"),
    (Screen.ADMIN, "Administration"),
]
# Names Quasar leaves out (WCAG 4.1.2): the top loading bar, and each upload slot's "Pick files" button, which
# is otherwise named the same in all four slots, so it takes the slot's title ("Add R-CC").
A11Y_JS = """
const name = () => {
  document.querySelectorAll('.q-loading-bar:not([aria-label])').forEach(el => el.setAttribute('aria-label', 'Loading'));
  document.querySelectorAll('.q-uploader').forEach(u => {
    const title = u.querySelector('.q-uploader__title'), button = u.querySelector('.q-uploader__header .q-btn');
    if (title && button && button.getAttribute('aria-label') !== title.innerText)
      button.setAttribute('aria-label', title.innerText);
  });
};
new MutationObserver(name).observe(document.body, {childList: true, subtree: true});
"""
# Sends at most one "still here" message every 30 s while the reader moves the mouse, types or scrolls.
ACTIVITY_JS = """
(() => {
  let last = 0;
  const ping = () => {
    const t = Date.now();
    if (t - last > 30000) { last = t; emitEvent('mii_activity'); }
  };
  ['mousemove', 'mousedown', 'keydown', 'scroll', 'touchstart', 'wheel']
    .forEach(e => window.addEventListener(e, ping, {passive: true}));
})();
"""


# ---------------------------------------------------------------- session helpers
def _session() -> dict[str, Any]:
    return app.storage.user  # type: ignore[return-value]


def _sign_in_ticket(user_id: str, role: str) -> str:
    """Sign-in finishes at /auth/complete, which gives the browser a new session ID (ASVS 3.2.1)."""
    _session().clear()
    return security.issue(security.session_id(security.current_request()), {"user_id": user_id, "role": role})


def _touch() -> None:
    if _session().get("user_id"):
        _session()["last_seen"] = guard.now().isoformat()


def _end_session(action: Action) -> None:
    s = _session()
    if s.get("user_id"):
        with session_scope() as db:
            user = get_user(db, s["user_id"])
            audit.record(db, action, user_id=user.user_id if user else None, entity="session")
    s.clear()


def _current_role() -> str | None:
    """Reads the role from the database on every request, so a role change or deactivation applies at once."""
    s = _session()
    if not s.get("user_id"):
        return None
    with session_scope() as db:
        role = session_role(db, s["user_id"])
    if role is None:
        s.clear()
        return None
    s["role"] = role
    return role


def _record_denied(screen: Screen) -> None:
    s = _session()
    with session_scope() as db:
        user = get_user(db, s["user_id"]) if s.get("user_id") else None
        audit.record(
            db, Action.ACCESS_DENIED, user_id=user.user_id if user else None, entity="screen", entity_id=screen.value
        )


def _forbidden(screen: Screen) -> HTMLResponse:
    _record_denied(screen)
    s = _session()
    home = guard.PATHS[HOME[Role(s["role"])]] if s.get("role") else "/login"
    return HTMLResponse(
        status_code=403,
        content="<!doctype html><html lang='en'><title>MII · No access</title>"
        f"<body style='font-family:Arial;padding:48px'>"
        f"<h1>You don't have access to this screen</h1><p>Your role can't open it. "
        f"<a href='{home}'>Go to your home screen</a>.</p></body>",
    )


# ---------------------------------------------------------------- layout
def _style() -> None:
    ui.add_css(CSS)
    # Style-guide colours for buttons, focus rings and notifications (Quasar's defaults fail 4.5:1 contrast).
    ui.colors(primary=T["pine"], positive=T["pine"], negative=T["high"], warning=T["mid"], info=T["low"])
    ui.add_body_html(f"<script>{A11Y_JS}</script>")


def _shell(title: str) -> None:
    _style()
    ui.add_body_html(f"<script>{ACTIVITY_JS}</script>")
    ui.on("mii_activity", lambda _: _touch())
    ui.timer(30, _check_idle)
    s = _session()
    with session_scope() as db:
        user = get_user(db, s["user_id"])
        name = user.full_name if user else ""
    role = Role(s["role"])
    with (
        ui.header()
        .classes("items-center justify-between px-6 py-3")
        .style(f"background:{T['surface']};color:{T['ink']}")
    ):
        with ui.row().classes("items-center gap-6"):
            ui.label("MII").classes("text-2xl font-bold").style(f"color:{T['pine']}")
            for screen, label in NAV:
                if allowed(role, screen):
                    ui.link(label, guard.PATHS[screen]).classes("font-bold").style(f"color:{T['ink']}")
        with ui.row().classes("items-center gap-4"):
            if allowed(role, Screen.CASE_RESULT):
                _high_badge()
            ui.label(f"{name} · {ROLE_LABEL[role]}").style(f"color:{T['ink2']}")
            ui.button("Sign out", on_click=lambda: ui.navigate.to("/logout")).props("outline")
    ui.label(title).classes("text-3xl font-bold mt-4")
    ui.label("Decision support only. The radiologist makes the final call.").style(f"color:{T['ink2']}")


def _high_badge() -> None:
    """FR-14: unread High cases, refreshed every 5 s; a toast when a new one arrives (within 10 s of completion)."""
    state = {"n": -1}
    with ui.link(target="/worklist").classes("no-underline"):
        badge = ui.label("").classes("px-3 py-1 rounded-full font-bold text-sm").mark("high-badge")

    def update() -> None:
        try:
            with session_scope() as db:
                n = worklist.unread_high(db)
        except Exception:  # a database hiccup must not break the page; the next tick tries again
            return
        if state["n"] >= 0 and n > state["n"]:
            ui.notify(f"New High-priority case on the worklist ({n} unread).", type="warning", position="top-right")
        state["n"] = n
        badge.text = f"▲ {n} High unread" if n else "No High unread"
        badge.style(f"background:{T['high_s'] if n else T['canvas']};color:{T['high'] if n else T['ink3']}")

    update()
    ui.timer(5, update)


def _check_idle() -> None:
    last = _session().get("last_seen")
    if last and guard.decide(_session(), Screen.MODEL_CARD, at=guard.now()).reason == "idle":
        ui.navigate.to("/logout?reason=idle")


def _guard(screen: Screen) -> Response | None:
    """None if the signed-in user may open the screen now; otherwise the response to send instead."""
    if _current_role() is None:
        return RedirectResponse("/login")
    decision = guard.decide(_session(), screen, at=guard.now())
    if decision.kind == "login":
        return RedirectResponse("/logout?reason=idle" if decision.reason == "idle" else "/login")
    if decision.kind == "forbidden":
        return _forbidden(screen)
    _touch()
    return None


def protected(screen: Screen, title: str) -> Callable[[Callable[[], None]], Callable[[], Any]]:
    """Decorator for every screen except sign-in: checks sign-in, idle time and role before rendering."""

    def wrap(render: Callable[[], None]) -> Callable[[], Any]:
        def page() -> Any:
            if (refused := _guard(screen)) is not None:
                return refused
            _shell(title)
            render()
            return None

        ui.page(guard.PATHS[screen], title=f"MII · {title}")(page)
        return page

    return wrap


# ---------------------------------------------------------------- pages
def build() -> None:
    """Register every route. Called once by main(), and again by each UI test."""
    app.add_static_files("/static", STATIC)

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok", "version": __version__}  # the deploy smoke test compares it with the tag

    @app.get("/api/v1/me")
    def me() -> dict[str, str]:
        role = _current_role()
        if role is None:
            raise HTTPException(status_code=401, detail="Sign in first.")
        return {"user_id": _session()["user_id"], "role": role, "home": guard.PATHS[HOME[Role(role)]]}

    @app.get("/api/v1/audit")
    def audit_events(limit: int = 50) -> list[dict[str, Any]]:
        role = _current_role()
        if role is None:
            raise HTTPException(status_code=401, detail="Sign in first.")
        if not allowed(role, Screen.ADMIN):
            _record_denied(Screen.ADMIN)
            raise HTTPException(status_code=403, detail="Your role can't read the audit log.")
        with session_scope() as db:
            return [r.model_dump(mode="json") for r in audit.recent(db, min(limit, 500))]

    @ui.page("/login", title="MII · Sign in")
    def login(idle: str = "") -> Any:
        if _current_role() is not None:
            return RedirectResponse(guard.PATHS[HOME[Role(_session()["role"])]])
        _style()
        with ui.row().classes("w-full justify-center items-start gap-16 p-12 flex-wrap"):
            with ui.column().classes("max-w-md gap-4"):
                ui.label("MII").classes("text-5xl font-bold").style(f"color:{T['pine']}")
                ui.label("Read the riskiest mammograms first.").classes("text-4xl font-bold")
                ui.label(
                    "Mammographic Implicit Insight sorts screening cases into High, Intermediate and Low priority "
                    "and shows why. Pronounced “M-two”."
                ).style(f"color:{T['ink2']}")
                ui.label(DISCLAIMER).classes("text-sm").style(f"color:{T['ink2']}")
            with ui.card().classes("mii-card p-8 w-96 gap-4"):
                ui.label("Sign in").classes("text-2xl font-bold")
                ui.label("Use your clinic account.").style(f"color:{T['ink2']}")
                if idle:
                    ui.label(f"You were signed out after {IDLE_MINUTES} minutes without activity.").props(
                        'role="status"'
                    ).style(f"color:{T['low']}")
                email = ui.input("E-mail").props('autocomplete="username" outlined').classes("w-full")
                password = (
                    ui.input("Password", password=True, password_toggle_button=True)
                    .props('autocomplete="current-password" outlined')
                    .classes("w-full")
                )
                error = ui.label("").props('role="alert"').style(f"color:{T['high']}")

                def submit() -> None:
                    with session_scope() as db:
                        result = authenticate(db, email.value or "", password.value or "")
                        user_id = str(result.user.user_id) if result.user else ""
                        role = result.user.role if result.user else ""
                    password.value = ""
                    if not result.ok:
                        error.text = result.message
                        return
                    ui.navigate.to(f"/auth/complete?t={_sign_in_ticket(user_id, role)}")

                password.on("keydown.enter", submit)
                ui.button("Sign in", on_click=submit).classes("w-full")
                ui.label("Forgot password? Ask your administrator.").classes("text-sm").style(f"color:{T['ink2']}")
                ui.label(f"Locks after {IDLE_MINUTES} minutes idle.").classes("text-sm").style(f"color:{T['ink3']}")
        return None

    @app.get("/auth/complete")
    async def complete_sign_in(request: Request, t: str = "") -> RedirectResponse:
        data = security.redeem(t, security.session_id(request))
        if data is None:  # expired, used twice, or opened in another browser
            return RedirectResponse("/login")
        await security.rotate(request, {**data, "last_seen": guard.now().isoformat()})
        return RedirectResponse(guard.PATHS[HOME[Role(data["role"])]])

    @app.get("/logout")
    async def logout(request: Request, reason: str = "") -> RedirectResponse:
        _end_session(Action.SESSION_LOCKED if reason == "idle" else Action.SIGN_OUT)
        await security.rotate(request)
        return RedirectResponse("/login?idle=1" if reason == "idle" else "/login")

    @ui.page("/")
    def index() -> RedirectResponse:
        role = _current_role()
        return RedirectResponse(guard.PATHS[HOME[Role(role)]] if role else "/login")

    worklist_page.register_page(protected, _session)

    intake.register_pages(protected, _guard, _shell, _session)
    protected(Screen.CASE_RESULT, "Case result")(
        lambda: ui.label("Open a case from the worklist.").classes("mii-card p-6 w-full")
    )
    reading.register_page(_guard, _shell, _session)

    def _media(image_id: str, heat: bool) -> Response:
        role = _current_role()
        if role is None:
            raise HTTPException(status_code=401, detail="Sign in first.")
        if not allowed(role, Screen.CASE_RESULT):
            _record_denied(Screen.CASE_RESULT)
            raise HTTPException(status_code=403, detail="Your role can't view mammograms.")
        with session_scope() as db:
            img = db.get(CaseImage, _uuid_or_404(image_id))
            if img is None:
                raise HTTPException(status_code=404, detail="No such image.")
            png = display.mammogram_png(image_store().get(img.blob_uri), img.file_kind)
            if not heat:
                return Response(png, media_type="image/png", headers=PRIVATE)
            stored = next(
                (h for r in analysis.results(db, img.case_id) for h in r.heatmaps_json if h["image_id"] == image_id),
                None,
            )
            if stored is None:
                raise HTTPException(status_code=404, detail="No heat-map for this image.")
            size = Image.open(io.BytesIO(png)).size
            return Response(display.heatmap_png(image_store().get(stored["blob_uri"]), size), media_type="image/png",
                            headers=PRIVATE)  # fmt: skip

    @app.get("/media/images/{image_id}.png")
    def media_image(image_id: str) -> Response:
        return _media(image_id, heat=False)

    @app.get("/media/heatmaps/{image_id}.png")
    def media_heatmap(image_id: str) -> Response:
        return _media(image_id, heat=True)

    history_page.register_page(protected, _session)
    model_card_page.register_page(protected)
    report_page.register_page(_guard, _shell, _session)
    admin_page.register_page(protected, _session)

    @app.get("/media/reports/{report_id}.pdf")
    def media_report(report_id: str) -> Response:
        role = _current_role()
        if role is None:
            raise HTTPException(status_code=401, detail="Sign in first.")
        if not (allowed(role, Screen.CASE_RESULT) or allowed(role, Screen.ADMIN)):
            _record_denied(Screen.CASE_RESULT)
            raise HTTPException(status_code=403, detail="Your role can't open reports.")
        with session_scope() as db:
            rep = db.get(Report, _uuid_or_404(report_id))
            if rep is None:
                raise HTTPException(status_code=404, detail="No such report.")
            pdf = image_store().get(rep.blob_uri)
            audit.record(db, Action.VIEW, user_id=uuid.UUID(_session()["user_id"]), entity="report",
                         entity_id=str(rep.case_id), detail="downloaded PDF")  # fmt: skip
        headers = {**PRIVATE, "Content-Disposition": f'attachment; filename="mii-report-{report_id[:8]}.pdf"'}
        return Response(pdf, media_type="application/pdf", headers=headers)

    models_page.register_page(protected, _session)


def _uuid_or_404(value: str) -> uuid.UUID:
    try:
        return uuid.UUID(value)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail="No such image.") from exc


def storage_secret(settings: Settings) -> str:
    """Signs the session cookie. Required in production; a random one is fine locally (sessions reset on restart)."""
    if settings.session_secret:
        return settings.session_secret
    if settings.environment == "production":
        raise RuntimeError("Set MII_SESSION_SECRET in production.")
    return secrets.token_urlsafe(32)


def main() -> None:
    settings = Settings()
    production = settings.environment == "production"
    observability.init_sentry(settings, "web")
    build()
    app.add_middleware(security.SecurityHeaders, production=production)
    if jobs.queue_enabled():  # the analysis worker runs in this process (FR-07)
        app.on_startup(jobs.start_worker)
        app.on_shutdown(jobs.stop_worker)
    app.storage.max_tab_storage_age = timedelta(hours=12).total_seconds()
    ui.run(
        title="MII",
        port=int(os.environ.get("PORT", 8080)),
        reload=False,
        show=False,
        favicon="🩺",
        language="en-US",  # also sets <html lang>, which screen readers need (WCAG 3.1.1)
        storage_secret=storage_secret(settings),
        session_middleware_kwargs=security.cookie_options(production),
    )


if __name__ in {"__main__", "__mp_main__"}:
    main()
