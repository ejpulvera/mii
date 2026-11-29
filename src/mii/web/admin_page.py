"""W9 Administration (FR-20 to FR-23): users and roles, thresholds with two-person approval, service health, exports."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

from nicegui import ui

from mii import __version__, jobs
from mii.db.session import session_scope
from mii.domain.access import Role, Screen
from mii.domain.audit import Action
from mii.domain.cases import Status
from mii.domain.thresholds import ThresholdError
from mii.services import audit, export, models_registry, thresholds, users_admin
from mii.services.auth import AccountError
from mii.services.inference_client import InferenceUnavailable
from mii.services.storage import fernet_key
from mii.settings import Settings
from mii.web.theme import T

ROLE_TEXT = {
    Role.TECHNOLOGIST: "registers cases, uploads images",
    Role.RADIOLOGIST: "reads, accepts or overrides, reports",
    Role.ADMINISTRATOR: "users, settings, audit export",
    Role.MODEL_DEVELOPER: "validates and activates model versions",
}


def register_page(
    protected: Callable[[Screen, str], Callable[[Callable[[], None]], Any]], session: Callable[[], dict[str, Any]]
) -> None:
    @protected(Screen.ADMIN, "Administration")
    def admin() -> None:
        me = uuid.UUID(session()["user_id"])
        ui.label("Users, thresholds, service health and exports").style(f"color:{T['ink2']}")
        with ui.row().classes("w-full gap-5 items-start no-wrap"):
            with ui.column().classes("grow gap-5"):
                _users(me)
                _thresholds(me)
            with ui.column().classes("w-[26rem] shrink-0 gap-5"):
                _roles()
                _health()
                _exports(me)


def _users(me: uuid.UUID) -> None:
    @ui.refreshable
    def table() -> None:
        with session_scope() as db:
            rows = users_admin.list_users(db)
        roles = {r.value: r.value.replace("_", " ").capitalize() for r in Role}
        for u in rows:
            uid = u.user_id

            def change_role(e: Any, uid: uuid.UUID = uid) -> None:
                act(
                    lambda db: users_admin.set_role(db, uid, e.value, by=me),
                    "Role changed; it applies at the next request.",
                )

            def set_active(active: bool, uid: uuid.UUID = uid) -> None:
                done = "Reactivated." if active else "Deactivated; signed out at their next request."
                act(lambda db: users_admin.set_active(db, uid, active, by=me), done)

            def unlock(uid: uuid.UUID = uid) -> None:
                act(lambda db: users_admin.unlock(db, uid, by=me), "Unlocked.")

            with ui.row().classes("w-full items-center no-wrap gap-3 py-1").mark(f"user-{u.email}"):
                ui.label(u.full_name).classes("w-40 font-bold")
                ui.label(u.email).classes("w-56 text-sm").style(f"color:{T['ink2']}")
                ui.select(roles, value=u.role, on_change=change_role).props("dense outlined").classes("w-48").mark(
                    f"role-{u.email}"
                )
                ui.label(u.last_active.strftime("%d %b %H:%M") if u.last_active else "never").classes("w-28 text-sm")
                colour = {"Active": "pine", "Locked": "high", "Deactivated": "ink3"}[u.status]
                ui.label(u.status).classes("w-24 font-bold text-sm").style(f"color:{T[colour]}")
                if u.status == "Locked":
                    ui.button("Unlock", on_click=lambda _=None, f=unlock: f()).props("flat dense")
                if u.status == "Deactivated":
                    ui.button("Reactivate", on_click=lambda _=None, f=set_active: f(True)).props("flat dense")
                elif uid != me:
                    ui.button("Deactivate", on_click=lambda _=None, f=set_active: f(False)).props(
                        "flat dense color=negative"
                    ).mark(f"deactivate-{u.email}")

    def act(change: Callable[[Any], Any], message: str) -> None:
        try:
            with session_scope() as db:
                change(db)
        except AccountError as exc:
            ui.notify(str(exc), type="warning")
        else:
            ui.notify(message, type="positive")
        table.refresh()

    with ui.card().classes("mii-card p-6 w-full gap-2"):
        with ui.row().classes("w-full justify-between items-center"):
            ui.label("Users").classes("text-xl font-bold")
            ui.button("Invite user", on_click=lambda: _invite(me, table.refresh)).props("outline")
        table()


def _invite(me: uuid.UUID, done: Callable[[], None]) -> None:
    with ui.dialog() as dialog, ui.card().classes("mii-card p-6 w-[28rem] gap-3").mark("invite-dialog"):
        ui.label("Invite user").classes("text-xl font-bold")
        name = ui.input("Full name").props("outlined").classes("w-full")
        email = ui.input("E-mail").props("outlined").classes("w-full")
        role = (
            ui.select(
                {r.value: r.value.replace("_", " ").capitalize() for r in Role},
                value=Role.RADIOLOGIST.value,
                label="Role",
            )
            .props("outlined")
            .classes("w-full")
        )
        result = ui.label("").classes("text-sm")

        def create() -> None:
            try:
                with session_scope() as db:
                    _, password = users_admin.invite(
                        db, email=email.value or "", full_name=name.value or "", role=role.value, by=me
                    )
            except AccountError as exc:
                result.text = str(exc)
                result.style(f"color:{T['high']}")
                return
            result.text = f"Created. Temporary password (shown once): {password}"
            result.style(f"color:{T['pine']}").mark("temp-password")
            done()

        with ui.row().classes("w-full justify-end"):
            ui.button("Close", on_click=dialog.close).props("flat")
            ui.button("Create account", on_click=create)
    dialog.open()


def _thresholds(me: uuid.UUID) -> None:
    @ui.refreshable
    def body() -> None:
        with session_scope() as db:
            mv = models_registry.active(db)
            waiting = [
                (c.change_id, c.t_low, c.t_high, c.old_t_low, c.old_t_high, c.reason, c.proposed_by)
                for c in thresholds.pending(db)
            ]
            past = [(c.proposed_at, c.status, c.t_low, c.t_high) for c in thresholds.history(db, 5)]
            current = (mv.model_version_id, mv.t_low, mv.t_high, mv.bundle_t_low, mv.bundle_t_high) if mv else None
        if current is None:
            ui.label("No model version is active yet.").style(f"color:{T['ink3']}")
            return
        vid, t_low, t_high, b_low, b_high = current
        ui.label(
            f"{vid}: t_low {t_low:.3f}, t_high {t_high:.3f}"
            + (f" (bundle: {b_low:.3f} / {b_high:.3f})" if b_low is not None and b_high is not None else "")
        ).mark("current-thresholds")
        for cid, n_low, n_high, o_low, o_high, reason, by in waiting:
            with (
                ui.column()
                .classes("w-full p-3 gap-1")
                .style(f"background:{T['mid_s']};border-radius:16px")
                .mark("pending-change")
            ):
                ui.label(f"Waiting for a second administrator: {o_low:.3f}/{o_high:.3f} → {n_low:.3f}/{n_high:.3f}")
                ui.label(reason).classes("text-sm")
                if by == me:
                    ui.label("You proposed this; another administrator must decide.").classes("text-sm")
                with ui.row():
                    ui.button("Approve", on_click=lambda c=cid: decide(c, True)).props("dense").mark("approve")
                    ui.button("Reject", on_click=lambda c=cid: decide(c, False)).props("dense flat")
        if not waiting:
            with ui.row().classes("items-end gap-3"):
                low = ui.number("New t_low", value=t_low, format="%.3f", step=0.005, min=0, max=1).props(
                    "outlined dense"
                )
                high = ui.number("New t_high", value=t_high, format="%.3f", step=0.005, min=0, max=1).props(
                    "outlined dense"
                )
                reason = ui.input("Reason (e.g. local calibration study)").props("outlined dense").classes("w-72")
                ui.button("Propose", on_click=lambda: propose(low.value, high.value, reason.value or "")).mark(
                    "propose"
                )
        for when, status, n_low, n_high in past:
            ui.label(f"{when:%d %b %H:%M} · {status} · {n_low:.3f} / {n_high:.3f}").classes("text-xs").style(
                f"color:{T['ink3']}"
            )

    def propose(low: float | None, high: float | None, reason: str) -> None:
        try:
            with session_scope() as db:
                thresholds.propose(db, t_low=float(low or 0), t_high=float(high or 0), reason=reason, by=me)
        except ThresholdError as exc:
            ui.notify(str(exc), type="warning")
        else:
            ui.notify("Proposed. It stays inactive until another administrator approves it.")
        body.refresh()

    def decide(change_id: uuid.UUID, approve: bool) -> None:
        try:
            with session_scope() as db:
                thresholds.decide(db, change_id, approve=approve, by=me)
        except ThresholdError as exc:
            ui.notify(str(exc), type="warning")
        else:
            ui.notify("Approved: new analyses use these thresholds." if approve else "Rejected.")
        body.refresh()

    with ui.card().classes("mii-card p-6 w-full gap-2"):
        ui.label("Triage thresholds").classes("text-xl font-bold")
        ui.label("A change needs a second administrator's approval. Cases analysed earlier keep their tier.").classes(
            "text-sm"
        ).style(f"color:{T['ink2']}")
        body()


def _roles() -> None:
    with ui.card().classes("mii-card p-6 w-full gap-1"):
        ui.label("Roles").classes("text-xl font-bold")
        for role, text in ROLE_TEXT.items():
            with ui.row().classes("gap-2 no-wrap"):
                ui.label(role.value.replace("_", " ").capitalize()).classes("font-bold w-36")
                ui.label(text).classes("text-sm").style(f"color:{T['ink2']}")


def _health() -> None:
    with session_scope() as db:
        from sqlmodel import col, func, select

        from mii.db.models import ExamCase

        counts = dict(db.exec(select(ExamCase.status, func.count()).group_by(col(ExamCase.status))).all())
    try:
        info = jobs.inference().model()
        inference = f"ready · {info.get('model_version')}"
    except (InferenceUnavailable, ValueError) as exc:
        inference = f"not ready · {exc}"
    storage = Settings().storage_connection
    backend = (
        "local folder" if storage.startswith("file://") else "Azurite" if "UseDevelopment" in storage else "Azure Blob"
    )
    with ui.card().classes("mii-card p-6 w-full gap-1").mark("health"):
        ui.label("Service health").classes("text-xl font-bold")
        running = counts.get(Status.QUEUED.value, 0) + counts.get(Status.ANALYSING.value, 0)
        queue = f"{running} running · {counts.get(Status.FAILED.value, 0)} failed"
        for k, v in (
            ("Web app", f"running · v{__version__}"),
            ("Inference service", inference),
            ("Job queue", queue),
            ("Image storage", backend),
        ):
            with ui.row().classes("gap-2 no-wrap"):
                ui.label(k).classes("font-bold w-36")
                ui.label(v).classes("text-sm")


def _exports(me: uuid.UUID) -> None:
    def results() -> None:
        with session_scope() as db:
            data = export.results_csv(db, fernet_key(Settings()))
            audit.record(db, Action.EXPORT, user_id=me, entity="results", detail="de-identified results CSV")
        ui.download.content(data.encode(), f"mii-results-{date.today()}.csv", "text/csv")

    def audit_log() -> None:
        with session_scope() as db:
            data = export.audit_csv(
                db,
                since.value and date.fromisoformat(since.value) or date.today(),
                until.value and date.fromisoformat(until.value) or date.today(),
            )
            audit.record(db, Action.EXPORT, user_id=me, entity="audit_log", detail=f"{since.value} to {until.value}")
        ui.download.content(data.encode(), f"mii-audit-{since.value}-{until.value}.csv", "text/csv")

    with ui.card().classes("mii-card p-6 w-full gap-2"):
        ui.label("Exports").classes("text-xl font-bold")
        ui.label("Results and reviews, de-identified: case hashes only, no patient codes (FR-21).").classes(
            "text-sm"
        ).style(f"color:{T['ink2']}")
        ui.button("Export results CSV", on_click=results).props("outline").mark("export-results")
        ui.label("Audit log: every upload, view, override and report, with user and time.").classes(
            "text-sm mt-2"
        ).style(f"color:{T['ink2']}")
        with ui.row().classes("gap-2"):
            since = ui.input("From", value=(date.today() - timedelta(days=14)).isoformat()).props(
                'outlined dense type="date"'
            )
            until = ui.input("To", value=date.today().isoformat()).props('outlined dense type="date"')
        ui.button("Export audit log", on_click=audit_log).props("outline").mark("export-audit")
