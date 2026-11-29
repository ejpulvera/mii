"""W9 Administration (FR-20 to FR-23): users and roles, thresholds with two-person approval, service health, exports."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from html import escape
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
from mii.web import layout
from mii.web.components import initials, status_pill, tier_icon_svg
from mii.web.theme import T

ROLE_TEXT = {
    Role.TECHNOLOGIST: "registers cases, uploads images",
    Role.RADIOLOGIST: "reads, accepts or overrides, reports",
    Role.ADMINISTRATOR: "users, settings, audit export",
    Role.MODEL_DEVELOPER: "validates and activates model versions",
}


def register_page(
    protected: Callable[..., Callable[[Callable[[], None]], Any]], session: Callable[[], dict[str, Any]]
) -> None:
    @protected(Screen.ADMIN, "Administration", "Users, thresholds, service health and exports")
    def admin() -> None:
        me = uuid.UUID(session()["user_id"])
        with ui.element("div").classes("mii-split"):
            with ui.element("div").classes("mii-stack min-w-0"):
                _users(me)
                _thresholds(me)
            with ui.element("div").classes("mii-stack min-w-0"):
                _health()
                _exports(me)


USER_COLS = "minmax(200px, 1.6fr) 190px 110px 110px 120px"
TONE = {"Active": "ok", "Locked": "bad", "Deactivated": "off"}
AVATAR_TINTS = ["dusk", "glacier", "mint", "lilac", "line"]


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

            tint = T[AVATAR_TINTS[hash(u.email) % len(AVATAR_TINTS)]]
            with layout.table_row(USER_COLS, min_width=760).mark(f"user-{u.email}"):
                ui.html(
                    f'<div style="display:flex;align-items:center;gap:12px;min-width:0"><span class="mii-avatar" '
                    f'style="background:{tint};color:{T["ink"]}">{escape(initials(u.full_name))}</span>'
                    f'<span style="min-width:0"><b style="display:block;font-size:15px">{escape(u.full_name)}</b>'
                    f'<span class="text-xs mii-faint">{escape(u.email)}</span></span></div>'
                ).style("display:contents")
                ui.select(roles, value=u.role, on_change=change_role).props(
                    f'outlined dense options-dense aria-label="Role of {u.full_name}"'
                ).classes("mii-pill").mark(f"role-{u.email}")
                ui.label(_ago(u.last_active)).classes("text-sm mii-muted")
                ui.html(status_pill(u.status, TONE[u.status]))
                with ui.row().classes("justify-end no-wrap gap-0"):
                    if u.status == "Locked":
                        ui.button("Unlock", on_click=lambda _=None, f=unlock: f()).props("flat dense no-caps").classes(
                            "mii-small"
                        )
                    if u.status == "Deactivated":
                        ui.button("Reactivate", on_click=lambda _=None, f=set_active: f(True)).props(
                            "flat dense no-caps"
                        ).classes("mii-small")
                    elif uid != me:
                        ui.button("Deactivate", on_click=lambda _=None, f=set_active: f(False)).props(
                            "flat dense no-caps"
                        ).classes("mii-small").style(f"color:{T['high']}").mark(f"deactivate-{u.email}")

    def act(change: Callable[[Any], Any], message: str) -> None:
        try:
            with session_scope() as db:
                change(db)
        except AccountError as exc:
            ui.notify(str(exc), type="warning")
        else:
            ui.notify(message, type="positive")
        table.refresh()

    with layout.card("p-8 w-full flex flex-col gap-2"):
        with ui.row().classes("w-full justify-between items-center mb-2"):
            ui.label("Users").classes("mii-h2")
            ui.button("Invite user", icon="person_add", on_click=lambda: _invite(me, table.refresh)).classes(
                "mii-quiet mii-small"
            )
        with ui.element("div").classes("mii-table"):
            layout.table_head(USER_COLS, ["Name", "Role", "Last active", "Status", ""], min_width=760)
            table()
        ui.label("Roles").classes("mii-h3 mt-6")
        ui.html(
            '<dl class="mii-kv" style="grid-template-columns:160px 1fr;gap:12px 16px">'
            + "".join(
                f"<dt style='color:{T['ink']};font-weight:700'>{r.value.replace('_', ' ').capitalize()}</dt>"
                f"<dd style='font-weight:400;color:{T['ink2']}'>{t}</dd>"
                for r, t in ROLE_TEXT.items()
            )
            + "</dl>"
        ).classes("w-full")


def _invite(me: uuid.UUID, done: Callable[[], None]) -> None:
    with (
        ui.dialog() as dialog,
        ui.card().classes("mii-card p-8 w-[30rem] max-w-full gap-3").style("border-radius:30px").mark("invite-dialog"),
    ):
        ui.label("Invite user").classes("text-[24px] font-bold").props('role="heading" aria-level="2"')
        ui.label("They sign in with a temporary password and choose their own.").classes("text-sm mii-muted")
        name = ui.input("Full name").props("outlined stack-label").classes("w-full mii-above")
        email = ui.input("E-mail").props("outlined stack-label").classes("w-full mii-above")
        role = (
            ui.select(
                {r.value: r.value.replace("_", " ").capitalize() for r in Role},
                value=Role.RADIOLOGIST.value,
                label="Role",
            )
            .props("outlined stack-label")
            .classes("w-full mii-above")
        )
        result = ui.label("").classes("text-sm").props('role="status"')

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

        with ui.row().classes("w-full justify-end gap-3 mt-4"):
            ui.button("Close", on_click=dialog.close).classes("mii-quiet")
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
            f"{vid} · t_low {t_low:.3f}, t_high {t_high:.3f}"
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
            with ui.element("div").classes("flex flex-wrap gap-4 items-end w-full"):
                low = (
                    ui.number("New t_low", value=t_low, format="%.3f", step=0.005, min=0, max=1)
                    .props("outlined stack-label")
                    .classes("mii-above w-[120px]")
                )
                high = (
                    ui.number("New t_high", value=t_high, format="%.3f", step=0.005, min=0, max=1)
                    .props("outlined stack-label")
                    .classes("mii-above w-[120px]")
                )
                reason = (
                    ui.input("Reason (e.g. local calibration study)")
                    .props("outlined stack-label")
                    .classes("mii-above grow min-w-[220px]")
                )
                ui.button("Propose", on_click=lambda: propose(low.value, high.value, reason.value or "")).style(
                    "min-height:50px"
                ).mark("propose")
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

    with layout.card("p-8 w-full flex flex-col gap-3"):
        ui.label("Triage thresholds").classes("mii-h2")
        ui.label("A change needs a second administrator's approval. Cases analysed earlier keep their tier.").classes(
            "text-sm mii-muted"
        )
        body()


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
    sentry = "on" if Settings().sentry_dsn else "off (no MII_SENTRY_DSN)"
    running = counts.get(Status.QUEUED.value, 0) + counts.get(Status.ANALYSING.value, 0)
    failed = counts.get(Status.FAILED.value, 0)
    items = [
        ("Web app", f"running · v{__version__}", "ok"),
        ("Inference service", inference, "ok" if inference.startswith("ready") else "bad"),
        ("Job queue", f"{running} running · {failed} failed", "warn" if failed else "ok"),
        ("Image storage", backend, "ok"),
        ("Error tracking", f"Sentry {sentry}", "ok" if Settings().sentry_dsn else "warn"),
    ]
    with layout.card("p-8 w-full flex flex-col gap-5").mark("health"):
        ui.label("Service health").classes("mii-h2")
        for name, detail, tone in items:
            mark = (
                f'<span class="mii-dot" style="width:16px;height:16px;background:{T["pine"]}"></span>'
                if tone == "ok"
                else f'<span style="display:inline-flex">{tier_icon_svg("Intermediate", 16)}</span>'
                if tone == "warn"
                else f'<span style="display:inline-flex">{tier_icon_svg("High", 16)}</span>'
            )
            ui.html(
                f'<div style="display:grid;grid-template-columns:20px 1fr;gap:4px 14px;align-items:center">{mark}'
                f'<b style="font-size:15px">{escape(name)}</b><span></span>'
                f'<span class="text-[13px] mii-muted">{escape(detail)}</span></div>'
            ).classes("w-full")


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

    with layout.card("p-8 w-full flex flex-col gap-3"):
        ui.label("Audit log").classes("mii-h2")
        ui.label("Every upload, view, override and report is recorded with user and time. Patient codes only.").classes(
            "text-sm mii-muted"
        )
        with ui.element("div").classes("grid grid-cols-2 gap-3 w-full"):
            since = (
                ui.input("From", value=(date.today() - timedelta(days=14)).isoformat())
                .props('outlined stack-label type="date"')
                .classes("mii-above")
            )
            until = (
                ui.input("To", value=date.today().isoformat())
                .props('outlined stack-label type="date"')
                .classes("mii-above")
            )
        ui.button("Export audit log", on_click=audit_log).classes("mii-quiet w-full mt-2").mark("export-audit")
        ui.label("Results export").classes("mii-h3 mt-6")
        ui.label("Results and reviews, de-identified: case hashes only, no patient codes (FR-21).").classes(
            "text-sm mii-muted"
        )
        ui.button("Export results CSV", on_click=results).classes("mii-quiet w-full mt-2").mark("export-results")


def _ago(when: datetime | None) -> str:
    """'now', '8 min ago', 'yesterday', '41 days ago' (as in the wireframe)."""
    if when is None:
        return "never"
    now = datetime.now(UTC)
    when = when if when.tzinfo else when.replace(tzinfo=UTC)
    minutes = int((now - when).total_seconds() // 60)
    if minutes < 2:
        return "now"
    if minutes < 60:
        return f"{minutes} min ago"
    if minutes < 24 * 60:
        return f"{minutes // 60} h ago"
    days = minutes // (24 * 60)
    return "yesterday" if days == 1 else f"{days} days ago"
