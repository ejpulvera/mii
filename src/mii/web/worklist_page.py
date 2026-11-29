"""W2 Triage worklist (FR-12 to FR-14), laid out as in the wireframe. Radiologists and technologists; only
radiologists can open results."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from html import escape
from typing import Any

from nicegui import ui

from mii.db.session import session_scope
from mii.domain.access import Role, Screen, allowed
from mii.domain.triage import Tier
from mii.domain.worklist import DATE_WINDOWS, STATUSES, Row, filter_rows
from mii.services import models_registry, worklist
from mii.web import layout, shortcuts
from mii.web.components import TIER_COLOUR, keys_hint, probability_bar_html, tier_badge_html, tier_icon_svg
from mii.web.theme import T

PAGE_SIZE = 25  # rows drawn at once; 500 rows took over 1 s to draw and 13 s at p95 with 20 users (TC-27)
STAT_TEXT = {Tier.HIGH: "read first", Tier.INTERMEDIATE: "standard", Tier.LOW: "routine, still read"}
COLS = "150px 120px minmax(130px, 1fr) 210px 110px 130px 92px"
HEADS = ["Priority", "Case", "Patient code", "Probability", "Exam date", "Status", ""]
SPINNER = (
    f'<svg width="20" height="20" viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="8" fill="none" '
    f'stroke="{T["pine"]}" stroke-width="2.4" stroke-dasharray="14 6"/></svg>'
)


def reading_path(case_id: str) -> str:
    return f"/read/{case_id}"


def register_page(
    protected: Callable[..., Callable[[Callable[[], None]], Any]], session: Callable[[], dict[str, Any]]
) -> None:
    @protected(
        Screen.WORKLIST, "Triage worklist", f"Today, {date.today():%d %b %Y} · sorted by priority, then probability"
    )
    def page() -> None:
        role = Role(session()["role"])
        can_read = allowed(role, Screen.CASE_RESULT)
        if allowed(role, Screen.REGISTER_CASE):
            with layout.actions():
                ui.button("New case", on_click=lambda: ui.navigate.to("/cases/new")).style("min-width:160px")
        state: dict[str, Any] = {
            "tier": "All",
            "status": "Awaiting read",
            "window": "All dates",
            "search": "",
            "sel": 0,
        }

        def load() -> None:
            """One read of the list for the cards, the chips and the table, so their numbers always agree.

            The cards and the "All" chip count every case that passes the status, date and search filters, per
            tier; the table also applies the tier filter.
            """
            with session_scope() as db:
                all_rows = worklist.rows(db, include_reviewed=state["status"] != "Awaiting read")
                mv = models_registry.active(db)
                state["analysing"] = worklist.in_progress_count(db)
            state["thresholds"] = (mv.t_low, mv.t_high) if mv else (0.165, 0.504)
            base = filter_rows(all_rows, status=state["status"], window=state["window"], search=state["search"])
            state["base"] = base
            state["counts"] = {t: sum(1 for r in base if r.tier is t) for t in Tier}
            state["shown"] = [r for r in base if state["tier"] == "All" or r.tier.value == state["tier"]]
            state["sel"] = min(state["sel"], max(len(state["shown"]) - 1, 0))

        def redraw() -> None:
            load()
            stats.refresh()
            chips.refresh()
            table.refresh()

        def set_filter(**kw: Any) -> None:
            state.update(sel=0, **kw)
            redraw()

        @ui.refreshable
        def stats() -> None:
            caption = STAT_TEXT if state["status"] == "Awaiting read" else {t: state["status"].lower() for t in Tier}
            with ui.element("div").classes("mii-stats"):
                for tier in Tier:
                    on = state["tier"] == tier.value
                    with (
                        ui.element("button")
                        .classes("mii-glass mii-stat")
                        .style(f"outline:2px solid {T['pine'] if on else 'transparent'}")
                        .props(f'type="button" aria-pressed="{str(on).lower()}"')
                        .on("click", lambda _=None, t=tier.value: set_filter(tier="All" if state["tier"] == t else t))
                        .mark(f"stat-{tier.value}")
                    ):
                        ui.html(
                            f'<div class="k" style="color:{T[TIER_COLOUR[tier][0]]}">{tier_icon_svg(tier, 18)}'
                            f'{tier.value}</div><div class="v"><b>{state["counts"][tier]}</b>'
                            f"<span>{caption[tier]}</span></div>"
                        )
                with ui.element("div").classes("mii-glass mii-stat").style("cursor:default").mark("stat-progress"):
                    ui.html(
                        f'<div class="k" style="color:{T["pine"]}">{SPINNER}In progress</div>'
                        f'<div class="v"><b>{state["analysing"]}</b><span>analysing</span></div>'
                    )

        @ui.refreshable
        def chips() -> None:
            for label, value in [(f"All {len(state['base'])}", "All"), *[(t.value, t.value) for t in Tier]]:
                on = state["tier"] == value
                ui.button(label, on_click=lambda _=None, v=value: set_filter(tier=v)).props(
                    f'unelevated aria-pressed="{str(on).lower()}"'
                ).classes("mii-chip" + (" on" if on else "")).mark(f"chip-{value}")

        @ui.refreshable
        def table() -> None:
            shown: list[Row] = state["shown"]
            first = (state["sel"] // PAGE_SIZE) * PAGE_SIZE  # the page that holds the selected row
            with layout.card("p-4 w-full mii-fade"):
                with ui.element("div").classes("mii-table"):
                    layout.table_head(COLS, HEADS, min_width=980)
                    if not shown:
                        ui.label("No cases match these filters.").classes("mii-faint px-4 py-6")
                    for i, r in enumerate(shown[first : first + PAGE_SIZE], start=first):
                        _row(r, selected=i == state["sel"], can_read=can_read, thresholds=state["thresholds"])
                if len(shown) > PAGE_SIZE:
                    _pager(first, len(shown), lambda sel: (state.update(sel=sel), table.refresh()))

        load()
        stats()
        with ui.element("div").classes("mii-toolbar my-7"):
            with ui.row().classes("gap-[10px]").mark("filter-tier"):
                chips()
            ui.select(list(STATUSES), value="Awaiting read", on_change=lambda e: set_filter(status=e.value)).props(
                'outlined dense options-dense aria-label="Status"'
            ).classes("mii-pill").mark("filter-status")
            ui.select(list(DATE_WINDOWS), value="All dates", on_change=lambda e: set_filter(window=e.value)).props(
                'outlined dense options-dense aria-label="Date"'
            ).classes("mii-pill").mark("filter-date")
            ui.element("div").classes("grow")
            ui.input(
                placeholder="Search case or patient code", on_change=lambda e: set_filter(search=e.value or "")
            ).props('outlined dense clearable debounce=250 aria-label="Search case or patient code"').classes(
                "mii-pill w-80 max-w-full"
            ).mark("search").add_slot("prepend", '<q-icon name="search" />')
        table()
        ui.timer(10, redraw)  # new results and their counts appear without reloading (FR-14: within 10 s)

        def move(step: int) -> None:
            shown: list[Row] = state["shown"]
            if not shown:
                return
            state["sel"] = (state["sel"] + step) % len(shown)
            table.refresh()
            ui.run_javascript("document.querySelector('.mii-tr.sel')?.scrollIntoView({block: 'nearest'})")

        def on_key(key: str) -> None:
            shown: list[Row] = state["shown"]
            if key == "j":
                move(1)
            elif key == "k":
                move(-1)
            elif key == "enter" and shown and can_read:
                ui.navigate.to(reading_path(shown[state["sel"]].case_id))
            elif key == "?":
                shortcuts.show_help()

        shortcuts.on_key(on_key)
        with ui.row().classes("w-full items-center justify-between mt-5 gap-4"):
            keys_hint([("J", "next"), ("K", "previous"), ("Enter", "open"), ("?", "all shortcuts")])
            ui.label("Low-priority cases stay on the list and must be read.").classes("text-[13px] mii-muted")


def _pager(first: int, total: int, go: Callable[[int], None]) -> None:
    """Pages of PAGE_SIZE rows, worst first; J and K also move across pages."""
    last = min(first + PAGE_SIZE, total)
    with ui.element("div").classes("mii-pager").mark("pager"):
        ui.label(f"Showing {first + 1}–{last} of {total}").props('role="status"').classes("text-sm mii-muted")
        with ui.row().classes("gap-2"):
            prev = ui.button(f"Previous {PAGE_SIZE}", on_click=lambda: go(max(first - PAGE_SIZE, 0))).classes(
                "mii-quiet mii-small"
            )
            nxt = ui.button(f"Next {PAGE_SIZE}", on_click=lambda: go(first + PAGE_SIZE)).classes("mii-quiet mii-small")
            if first == 0:
                prev.props("disable")
            if last >= total:
                nxt.props("disable")


def _row(r: Row, *, selected: bool, can_read: bool, thresholds: tuple[float, float]) -> None:
    """One row is one HTML element plus the Open button: drawing ten elements per row was the worklist's main cost
    under load (TC-27). The whole row opens the case."""
    fg = T[TIER_COLOUR[r.tier][0]]
    status = "Reviewed" if r.reviewed else "Awaiting read"
    cells = (
        f"<div>{tier_badge_html(r.tier)}</div>"
        f'<div class="mii-cell-strong">{escape(r.case_code)}</div>'
        f"<div>{escape(r.patient_code)}</div>"
        f'<div style="display:flex;align-items:center;gap:12px"><b style="color:{fg};font-size:16px;width:38px">'
        f'{r.probability:.2f}</b><div style="width:130px">{probability_bar_html(r.probability, *thresholds, height=8)}'
        f"</div></div>"
        f'<div class="mii-muted">{r.exam_date:%d %b %Y}</div>'
        f'<div class="mii-muted text-sm">{status}</div>'
    )
    classes = "link" + (" sel" if selected else "")
    row = layout.table_row(COLS, min_width=980, classes=classes).mark(f"row-{r.case_code}")
    if can_read:
        row.on("click", lambda _=None, c=r.case_id: ui.navigate.to(reading_path(c)))
    with row:
        ui.html(cells).style("display:contents")
        if can_read:
            btn = ui.button("Open", on_click=lambda c=r.case_id: ui.navigate.to(reading_path(c))).props(
                f'aria-label="Open {r.case_code}"' + ("" if selected else " unelevated")
            )
            btn.classes("mii-small justify-self-end" + ("" if selected else " mii-quiet"))
        else:
            ui.label("")
