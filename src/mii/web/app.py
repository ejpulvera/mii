"""NiceGUI web app: `python -m mii.web` (Heroku web process).

Sprint 1: sign-in (W1), role-based access to every screen (FR-02), 15-minute idle lock and account lockout
(FR-03), and an audit row for every sign-in, sign-out, lock and refused access (FR-20).
Screens other than sign-in are placeholders until their sprint.
"""

from __future__ import annotations

import os
import secrets
from collections.abc import Callable
from datetime import timedelta
from typing import Any

from fastapi import HTTPException, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from nicegui import app, ui

from mii import jobs
from mii.db.session import session_scope
from mii.domain.access import HOME, Role, Screen, allowed
from mii.domain.audit import Action
from mii.domain.session_policy import IDLE_MINUTES
from mii.domain.triage import Thresholds, Tier, assign_tier, worklist_key
from mii.services import audit
from mii.services.auth import authenticate, get_user
from mii.settings import Settings
from mii.web import guard, intake, models_page
from mii.web.theme import CSS, T

TH = Thresholds(0.165, 0.504)  # mii-cbis-3.0; read from GET /v1/model in production
DEMO = [("C-10442", 0.91), ("C-10441", 0.44), ("C-10440", 0.06)]
ICON = {Tier.HIGH: "warning", Tier.INTERMEDIATE: "change_history", Tier.LOW: "circle"}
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


def _sign_in(user_id: str, role: str) -> None:
    s = _session()
    s.clear()
    s.update(user_id=user_id, role=role, last_seen=guard.now().isoformat())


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
        user = get_user(db, s["user_id"])
        if user is None or not user.is_active or user.locked_at is not None:
            s.clear()
            return None
        s["role"] = user.role
        return user.role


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
        content=f"<!doctype html><title>MII · No access</title><body style='font-family:Arial;padding:48px'>"
        f"<h1>You don't have access to this screen</h1><p>Your role can't open it. "
        f"<a href='{home}'>Go to your home screen</a>.</p></body>",
    )


# ---------------------------------------------------------------- layout
def _style() -> None:
    ui.add_css(CSS)
    ui.colors(primary=T["pine"])  # buttons and focus rings use the style guide's pine, not Quasar blue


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
            ui.label(f"{name} · {ROLE_LABEL[role]}").style(f"color:{T['ink2']}")
            ui.button("Sign out", on_click=lambda: ui.navigate.to("/logout")).props("outline")
    ui.label(title).classes("text-3xl font-bold mt-4")
    ui.label("Decision support only. The radiologist makes the final call.").style(f"color:{T['ink2']}")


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

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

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
                    _sign_in(user_id, role)
                    ui.navigate.to(guard.PATHS[HOME[Role(role)]])

                password.on("keydown.enter", submit)
                ui.button("Sign in", on_click=submit).classes("w-full")
                ui.label("Forgot password? Ask your administrator.").classes("text-sm").style(f"color:{T['ink2']}")
                ui.label(f"Locks after {IDLE_MINUTES} minutes idle.").classes("text-sm").style(f"color:{T['ink3']}")
        return None

    @ui.page("/logout")
    def logout(reason: str = "") -> RedirectResponse:
        _end_session(Action.SESSION_LOCKED if reason == "idle" else Action.SIGN_OUT)
        return RedirectResponse("/login?idle=1" if reason == "idle" else "/login")

    @ui.page("/")
    def index() -> RedirectResponse:
        role = _current_role()
        return RedirectResponse(guard.PATHS[HOME[Role(role)]] if role else "/login")

    @protected(Screen.WORKLIST, "Triage worklist")
    def worklist() -> None:
        rows = sorted(((c, p, assign_tier(p, TH)) for c, p in DEMO), key=lambda r: worklist_key(r[2], r[1]))
        with ui.column().classes("mii-card p-6 w-full gap-2"):
            ui.label("Demo cases until Sprint 4").classes("text-sm").style(f"color:{T['ink3']}")
            for case, p, tier in rows:
                with ui.row().classes("items-center gap-6"):
                    ui.icon(ICON[tier]).style(f"color:{T[{'High': 'high', 'Intermediate': 'mid', 'Low': 'low'}[tier]]}")
                    ui.label(tier.value).classes("w-32 font-bold")
                    ui.label(case).classes("w-28")
                    ui.label(f"{p:.2f}").classes("font-bold")

    def placeholder(sprint: int, what: str) -> Callable[[], None]:
        def render() -> None:
            ui.label(f"{what} arrives in Sprint {sprint}.").classes("mii-card p-6 w-full")

        return render

    intake.register_pages(protected, _guard, _shell, _session)
    protected(Screen.CASE_RESULT, "Case result")(placeholder(4, "The result viewer"))
    protected(Screen.HISTORY, "Case history")(placeholder(5, "Case history and search"))
    protected(Screen.MODEL_CARD, "Model card")(placeholder(5, "The model card"))
    models_page.register_page(protected, _session)

    @protected(Screen.ADMIN, "Administration")
    def admin() -> None:
        ui.label("User management arrives in Sprint 5. Recent audit events:").classes("mt-2")
        with session_scope() as db:
            rows = [
                {"at": r.at.strftime("%Y-%m-%d %H:%M:%S"), "action": r.action, "entity": r.entity, "detail": r.detail}
                for r in audit.recent(db, 50)
            ]
        ui.table(
            columns=[
                {"name": k, "label": k.capitalize(), "field": k, "align": "left"}
                for k in ("at", "action", "entity", "detail")
            ],
            rows=rows,
        ).classes("w-full")


def storage_secret(settings: Settings) -> str:
    """Signs the session cookie. Required in production; a random one is fine locally (sessions reset on restart)."""
    if settings.session_secret:
        return settings.session_secret
    if settings.environment == "production":
        raise RuntimeError("Set MII_SESSION_SECRET in production.")
    return secrets.token_urlsafe(32)


def main() -> None:
    settings = Settings()
    build()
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
        storage_secret=storage_secret(settings),
    )


if __name__ in {"__main__", "__mp_main__"}:
    main()
