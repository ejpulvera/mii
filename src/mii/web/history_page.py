"""W7 Case history (FR-19): finalised cases, reader-model agreement and each case's audit trail."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

from nicegui import ui
from sqlmodel import col, select

from mii.db.models import AuditLog, User
from mii.db.session import session_scope
from mii.domain.access import Role, Screen, allowed
from mii.services import history
from mii.web.components import tier_badge
from mii.web.theme import T

WINDOWS = {"Last 30 days": 30, "Last 7 days": 7, "Today": 0, "All dates": None}
AGREEMENT = {"all": "Agreed and overrides", "agreed": "Agreed only", "override": "Overrides only"}


def register_page(
    protected: Callable[[Screen, str], Callable[[Callable[[], None]], Any]], session: Callable[[], dict[str, Any]]
) -> None:
    @protected(Screen.HISTORY, "Case history")
    def page() -> None:
        can_read = allowed(Role(session()["role"]), Screen.CASE_RESULT)
        state: dict[str, Any] = {
            "window": "Last 30 days",
            "agreement": "all",
            "reviewer": None,
            "text": "",
            "open": None,
        }
        ui.label("Finalised cases and how the reader's decision compared with the model").style(f"color:{T['ink2']}")
        with session_scope() as db:
            people = {None: "Reader: all", **{uid: name for uid, name in history.reviewers(db)}}

        @ui.refreshable
        def body() -> None:
            days = WINDOWS[state["window"]]
            since = date.today() - timedelta(days=days) if days is not None else None
            with session_scope() as db:
                rows = history.search(
                    db, text=state["text"], since=since, reviewer=state["reviewer"], agreement=state["agreement"]
                )
                st = history.stats(db, 30)
            with ui.row().classes("w-full gap-5 items-start no-wrap"):
                with ui.card().classes("mii-card p-4 grow min-w-0 overflow-x-auto gap-1"):
                    with ui.row().classes("w-full text-sm font-bold px-2").style(f"color:{T['ink3']}"):
                        for head, w in (
                            ("Case", "w-28"),
                            ("Patient code", "w-36"),
                            ("Finalised", "w-36"),
                            ("Model", "w-32"),
                            ("Reader", "w-32"),
                            ("Reviewer", "w-32"),
                            ("Agreement", "w-28"),
                        ):
                            ui.label(head).classes(w)
                    if not rows:
                        ui.label("No finalised cases match.").style(f"color:{T['ink3']}")
                    for r in rows:
                        with (
                            ui.row()
                            .classes("w-full items-center px-2 py-1 cursor-pointer no-wrap")
                            .on("click", lambda _=None, c=r.case_id, code=r.case_code: show_trail(c, code))
                            .mark(f"hist-{r.case_code}")
                        ):
                            if can_read:
                                ui.link(r.case_code, f"/read/{r.case_id}").classes("w-28 font-bold")
                            else:
                                ui.label(r.case_code).classes("w-28 font-bold")
                            ui.label(r.patient_code).classes("w-36")
                            ui.label(f"{r.finalised:%d %b %H:%M}").classes("w-36").style(f"color:{T['ink2']}")
                            with ui.element("div").classes("w-32"):
                                tier_badge(r.model_tier)
                            with ui.element("div").classes("w-32"):
                                tier_badge(r.reader_tier)
                            ui.label(r.reviewer).classes("w-32 text-sm")
                            if r.agreed:
                                ui.label("Agreed").classes("w-28").style(f"color:{T['ink2']}")
                            else:
                                ui.label("Override").classes("w-28 font-bold text-sm px-3 rounded-full").style(
                                    f"background:{T['dusk']};color:#8A4B2C"
                                )
                with ui.column().classes("w-72 shrink-0 gap-4"):
                    with ui.card().classes("mii-card p-5 w-full gap-1").mark("history-stats"):
                        ui.label("Last 30 days").classes("font-bold")
                        agree = f"{st.agreement:.0%}" if st.agreement is not None else "—"
                        for k, v in (
                            ("Cases finalised", st.finalised),
                            ("Agreement with model", agree),
                            ("Upgraded by reader", st.upgraded),
                            ("Downgraded by reader", st.downgraded),
                        ):
                            with ui.row().classes("w-full justify-between"):
                                ui.label(k).style(f"color:{T['ink2']}")
                                ui.label(str(v)).classes("font-bold")
                    trail_area = ui.column().classes("w-full")
                    state["trail_area"] = trail_area

        def show_trail(case_id: uuid.UUID, code: str) -> None:
            with session_scope() as db:
                names = {u.user_id: u.full_name for u in db.exec(select(User))}
                events = [
                    (a.at, names.get(a.user_id, "system") if a.user_id else "system", a.action, a.detail)
                    for a in db.exec(
                        select(AuditLog).where(AuditLog.entity_id == code).order_by(col(AuditLog.event_id))
                    )
                ]
            area = state["trail_area"]
            area.clear()
            with area, ui.card().classes("mii-card p-5 w-full gap-1").mark("audit-trail"):
                ui.label(f"{code} audit trail").classes("font-bold")
                for at, who, action, detail in events:
                    ui.label(f"{at:%d %b %H:%M} · {who} · {action}" + (f" · {detail}" if detail else "")).classes(
                        "text-sm"
                    )

        with ui.row().classes("items-center gap-3"):
            ui.select(
                list(WINDOWS), value="Last 30 days", on_change=lambda e: (state.update(window=e.value), body.refresh())
            ).props("dense outlined")
            ui.select(
                AGREEMENT, value="all", on_change=lambda e: (state.update(agreement=e.value), body.refresh())
            ).props("dense outlined").mark("filter-agreement")
            ui.select(people, value=None, on_change=lambda e: (state.update(reviewer=e.value), body.refresh())).props(
                "dense outlined"
            )
            ui.input(
                placeholder="Case code, patient code or case ID",
                on_change=lambda e: (state.update(text=e.value or ""), body.refresh()),
            ).props("dense outlined clearable").classes("w-80").mark("history-search")
        body()
