"""W7 Case history (FR-19): finalised cases, reader-model agreement and each case's audit trail."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import date, timedelta
from html import escape
from typing import Any

from nicegui import ui
from sqlmodel import col, select

from mii.db.models import AuditLog, User
from mii.db.session import session_scope
from mii.domain.access import Role, Screen, allowed
from mii.services import history
from mii.web import layout
from mii.web.components import status_pill, tier_badge_html
from mii.web.theme import T

WINDOWS = {"Last 30 days": 30, "Last 7 days": 7, "Today": 0, "All dates": None}
AGREEMENT = {"all": "Agreed and overrides", "agreed": "Agreed only", "override": "Overrides only"}


COLS = "minmax(120px, 1fr) 120px 150px 160px 100px"
HEADS = ["Case", "Finalised", "Model", "Reader", "Agreement"]
ACTION_TEXT = {
    "upload": "Uploaded",
    "analysis": "Analysed",
    "view": "Opened",
    "review": "Reviewed",
    "export": "Report generated",
    "create": "Recorded",
}


def _birads(code: str | None) -> str:
    return f"BI-RADS {code}" if code else "BI-RADS not recorded"


def register_page(
    protected: Callable[..., Callable[[Callable[[], None]], Any]], session: Callable[[], dict[str, Any]]
) -> None:
    @protected(Screen.HISTORY, "Case history", "Finalised cases and how the reader's decision compared with the model")
    def page() -> None:
        can_read = allowed(Role(session()["role"]), Screen.CASE_RESULT)
        state: dict[str, Any] = {
            "window": "Last 30 days",
            "agreement": "all",
            "reviewer": None,
            "text": "",
            "open": None,
        }
        with session_scope() as db:
            people = {None: "Reader: all", **{uid: name for uid, name in history.reviewers(db)}}

        with ui.element("div").classes("mii-toolbar mb-6"):
            ui.select(
                list(WINDOWS), value="Last 30 days", on_change=lambda e: (state.update(window=e.value), body.refresh())
            ).props('outlined dense options-dense aria-label="Period"').classes("mii-pill")
            ui.select(
                AGREEMENT, value="all", on_change=lambda e: (state.update(agreement=e.value), body.refresh())
            ).props('outlined dense options-dense aria-label="Agreement"').classes("mii-pill").mark("filter-agreement")
            ui.select(people, value=None, on_change=lambda e: (state.update(reviewer=e.value), body.refresh())).props(
                'outlined dense options-dense aria-label="Reader"'
            ).classes("mii-pill")
            ui.element("div").classes("grow")
            ui.input(
                placeholder="Case code, patient code or case ID",
                on_change=lambda e: (state.update(text=e.value or ""), body.refresh()),
            ).props('outlined dense clearable debounce=250 aria-label="Search history"').classes(
                "mii-pill w-80 max-w-full"
            ).mark("history-search").add_slot("prepend", '<q-icon name="search" />')

        @ui.refreshable
        def body() -> None:
            days = WINDOWS[state["window"]]
            since = date.today() - timedelta(days=days) if days is not None else None
            with session_scope() as db:
                rows = history.search(
                    db, text=state["text"], since=since, reviewer=state["reviewer"], agreement=state["agreement"]
                )
                st = history.stats(db, 30)
            if state["open"] is None and rows:
                state["open"] = (rows[0].case_id, rows[0].case_code)
            with ui.element("div").classes("mii-split-history mii-fade"):
                with layout.card("p-4 w-full min-w-0"):
                    with ui.element("div").classes("mii-table"):
                        layout.table_head(COLS, HEADS, min_width=640)
                        if not rows:
                            ui.label("No finalised cases match.").classes("mii-faint px-4 py-6")
                        for r in rows:
                            sel = state["open"] is not None and state["open"][0] == r.case_id
                            row = (
                                layout.table_row(COLS, min_width=640, classes="link" + (" sel" if sel else ""))
                                .on("click", lambda _=None, c=r.case_id, code=r.case_code: show_trail(c, code))
                                .mark(f"hist-{r.case_code}")
                            )
                            agreement = (
                                '<span class="mii-muted">Agreed</span>' if r.agreed else status_pill("Override", "warn")
                            )
                            with row:
                                with ui.column().classes("gap-0"):
                                    if can_read:
                                        ui.link(r.case_code, f"/read/{r.case_id}").classes(
                                            "mii-cell-strong no-underline"
                                        )
                                    else:
                                        ui.label(r.case_code).classes("mii-cell-strong")
                                    ui.label(r.patient_code).classes("text-xs mii-muted")
                                ui.html(
                                    f'<div class="mii-muted">{r.finalised:%d %b %H:%M}</div>'
                                    f"<div>{tier_badge_html(r.model_tier)}</div>"
                                    f'<div style="display:flex;flex-direction:column;align-items:flex-start;gap:3px">'
                                    f"{tier_badge_html(r.reader_tier)}"
                                    f'<span class="text-xs mii-muted">{_birads(r.birads)}</span></div>'
                                    f"<div>{agreement}</div>"
                                ).style("display:contents")
                with ui.column().classes("gap-6 w-full"):
                    with layout.card("p-[30px] w-full flex flex-col gap-5").mark("history-stats"):
                        ui.label("Last 30 days").classes("mii-h3")
                        agree = f"{st.agreement:.0%}" if st.agreement is not None else "—"
                        for k, v in (
                            ("Cases finalised", st.finalised),
                            ("Agreement with model", agree),
                            ("Upgraded by reader", st.upgraded),
                            ("Downgraded by reader", st.downgraded),
                        ):
                            with ui.row().classes("w-full justify-between items-baseline no-wrap"):
                                ui.label(k).classes("text-sm mii-muted")
                                ui.label(str(v)).classes("text-[20px] font-bold")
                    state["trail_area"] = ui.column().classes("w-full")
            if state["open"] is not None:
                show_trail(*state["open"])

        def show_trail(case_id: uuid.UUID, code: str) -> None:
            if state["open"] is None or state["open"][0] != case_id:
                state["open"] = (case_id, code)
                body.refresh()
                return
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
            with area, layout.card("p-[30px] w-full flex flex-col gap-4 mii-fade").mark("audit-trail"):
                ui.label(f"{code} audit trail").classes("mii-h3")
                if not events:
                    ui.label("No events recorded for this case.").classes("text-sm mii-faint")
                html = []
                for i, (at, who, action, detail) in enumerate(events):
                    last = " last" if i == len(events) - 1 else ""
                    what = ACTION_TEXT.get(action, action.replace("_", " ").capitalize())
                    html.append(
                        f'<div class="line{last}"></div><div class="font-bold" style="color:{T["ink2"]}">'
                        f"{at:%H:%M}</div><div>{escape(what)} by {escape(who)}"
                        + (f'<div class="text-xs mii-faint">{escape(detail)}</div>' if detail else "")
                        + f'<div class="text-xs mii-faint">{at:%d %b %Y}</div></div>'
                    )
                ui.html('<div class="mii-trail">' + "".join(html) + "</div>")

        body()
