"""W2 Triage worklist (FR-12 to FR-14). Radiologists and technologists; only radiologists can open results."""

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
from mii.web.components import TIER_COLOUR, probability_bar_html, tier_badge_html, tier_icon_svg
from mii.web.theme import T

PAGE_SIZE = 50  # rows drawn at once; 500 rows took over 1 s to draw and 13 s at p95 with 20 users (TC-27)
STAT_TEXT = {Tier.HIGH: "read first", Tier.INTERMEDIATE: "standard", Tier.LOW: "routine, still read"}


def reading_path(case_id: str) -> str:
    return f"/read/{case_id}"


def register_page(
    protected: Callable[[Screen, str], Callable[[Callable[[], None]], Any]], session: Callable[[], dict[str, Any]]
) -> None:
    @protected(Screen.WORKLIST, "Triage worklist")
    def page() -> None:
        can_read = allowed(Role(session()["role"]), Screen.CASE_RESULT)
        state: dict[str, Any] = {
            "tier": "All",
            "status": "Awaiting read",
            "window": "All dates",
            "search": "",
            "sel": 0,
        }
        ui.label(f"{date.today():%d %b %Y} · sorted by priority, then probability").style(f"color:{T['ink2']}")

        @ui.refreshable
        def body() -> None:
            with session_scope() as db:
                all_rows = worklist.rows(db, include_reviewed=state["status"] != "Awaiting read")
                unread_n = worklist.unread_counts(db)
                analysing = worklist.in_progress_count(db)
                mv = models_registry.active(db)
                thresholds = (mv.t_low, mv.t_high) if mv else (0.165, 0.504)
            shown = filter_rows(
                all_rows, tier=state["tier"], status=state["status"], window=state["window"], search=state["search"]
            )
            state["shown"] = shown
            state["sel"] = min(state["sel"], max(len(shown) - 1, 0))
            first = (state["sel"] // PAGE_SIZE) * PAGE_SIZE  # the page that holds the selected row
            page_rows = shown[first : first + PAGE_SIZE]
            with ui.row().classes("gap-4 w-full"):
                for tier in Tier:
                    n = unread_n.get(tier, 0)
                    with ui.card().classes("mii-card px-6 py-4 gap-1 min-w-52").mark(f"stat-{tier.value}"):
                        ui.html(
                            f'<span style="display:flex;gap:8px;align-items:center;font-weight:700;'
                            f'color:{T[TIER_COLOUR[tier][0]]}">{tier_icon_svg(tier, 16)}{tier.value}</span>'
                        )
                        ui.label(f"{n}  {STAT_TEXT[tier]}").classes("text-lg font-bold")
                with ui.card().classes("mii-card px-6 py-4 gap-1 min-w-52"):
                    ui.label("In progress").classes("font-bold").style(f"color:{T['pine']}")
                    ui.label(f"{analysing}  analysing").classes("text-lg font-bold")
            with ui.card().classes("mii-card p-4 w-full gap-1"):
                if not shown:
                    ui.label("No cases match these filters.").style(f"color:{T['ink3']}")
                with ui.row().classes("w-full text-sm font-bold px-3").style(f"color:{T['ink3']}"):
                    for head, width in (
                        ("Priority", "w-40"),
                        ("Case", "w-28"),
                        ("Patient code", "w-36"),
                        ("Probability", "w-56"),
                        ("Exam date", "w-28"),
                        ("Status", "w-32"),
                    ):
                        ui.label(head).classes(width)
                for i, r in enumerate(page_rows, start=first):
                    _row(r, selected=i == state["sel"], can_read=can_read, thresholds=thresholds)
                if len(shown) > PAGE_SIZE:
                    _pager(first, len(shown), lambda sel: (state.update(sel=sel), body.refresh()))
            ui.label("Low-priority cases stay on the list and must be read.").classes("text-sm").style(
                f"color:{T['ink2']}"
            )

        with ui.row().classes("items-center gap-3 flex-wrap"):
            ui.toggle(
                ["All", *[t.value for t in Tier]],
                value="All",
                on_change=lambda e: (state.update(tier=e.value, sel=0), body.refresh()),
            ).mark("filter-tier")
            ui.select(
                list(STATUSES),
                value="Awaiting read",
                on_change=lambda e: (state.update(status=e.value, sel=0), body.refresh()),
            ).mark("filter-status")
            ui.select(
                list(DATE_WINDOWS),
                value="All dates",
                on_change=lambda e: (state.update(window=e.value, sel=0), body.refresh()),
            ).mark("filter-date")
            ui.input(
                placeholder="Search case or patient code",
                on_change=lambda e: (state.update(search=e.value or "", sel=0), body.refresh()),
            ).props("outlined dense clearable").classes("w-72").mark("search")
        body()
        ui.timer(10, body.refresh)  # new results appear without reloading (FR-14: within 10 s)

        def on_key(e: Any) -> None:
            if not e.action.keydown:
                return
            shown: list[Row] = state.get("shown", [])
            key = str(e.key.name).lower()
            if key in ("j", "k") and shown:
                state["sel"] = (state["sel"] + (1 if key == "j" else -1)) % len(shown)
                body.refresh()
            elif key == "enter" and shown and can_read:
                ui.navigate.to(reading_path(shown[state["sel"]].case_id))
            elif key == "?":
                ui.notify(
                    "J next · K previous · Enter open · in a case: H heat-map, R reveal, A accept, O override, "
                    "1-4 views, + / - zoom",
                    multi_line=True,
                )

        ui.keyboard(on_key=on_key)
        with ui.row().classes("gap-4 text-sm").style(f"color:{T['ink2']}"):
            ui.label("J next · K previous · Enter open · ? all shortcuts")


def _pager(first: int, total: int, go: Callable[[int], None]) -> None:
    """Pages of PAGE_SIZE rows, worst first; J and K also move across pages."""
    last = min(first + PAGE_SIZE, total)
    with ui.row().classes("w-full items-center justify-between px-3 pt-2").mark("pager"):
        ui.label(f"Showing {first + 1}–{last} of {total}").props('role="status"').style(f"color:{T['ink2']}")
        with ui.row().classes("gap-2"):
            prev = ui.button(f"Previous {PAGE_SIZE}", on_click=lambda: go(max(first - PAGE_SIZE, 0))).props("outline")
            nxt = ui.button(f"Next {PAGE_SIZE}", on_click=lambda: go(first + PAGE_SIZE)).props("outline")
            if first == 0:
                prev.props("disable")
            if last >= total:
                nxt.props("disable")


def _row(r: Row, *, selected: bool, can_read: bool, thresholds: tuple[float, float]) -> None:
    """One row is a single HTML element plus the Open button: drawing 50 rows of ten elements each was the
    worklist's main cost under load (TC-27)."""
    style = f"background:{T['pine_s']};border-radius:18px" if selected else ""
    fg = T[TIER_COLOUR[r.tier][0]]
    status = "Reviewed" if r.reviewed else "Awaiting read"
    cells = (
        f'<div style="display:flex;align-items:center;width:100%">'
        f'<div class="w-40">{tier_badge_html(r.tier)}</div>'
        f'<div class="w-28 font-bold">{escape(r.case_code)}</div>'
        f'<div class="w-36">{escape(r.patient_code)}</div>'
        f'<div class="w-56" style="display:flex;align-items:center;gap:12px">'
        f'<span class="font-bold text-lg" style="color:{fg}">{r.probability:.2f}</span>'
        f'<div class="w-28">{probability_bar_html(r.probability, *thresholds)}</div></div>'
        f'<div class="w-28">{r.exam_date.isoformat()}</div>'
        f'<div class="w-32" style="color:{T["ink2"]}">{status}</div></div>'
    )
    with ui.row().classes("w-full items-center px-3 py-2 no-wrap").style(style).mark(f"row-{r.case_code}"):
        ui.html(cells).classes("grow")
        if can_read:
            ui.button("Open", on_click=lambda c=r.case_id: ui.navigate.to(reading_path(c))).props(
                f'outline dense aria-label="Open {r.case_code}"'
            ).classes("shrink-0 px-4")
