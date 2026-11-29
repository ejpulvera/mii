"""W2 Triage worklist (FR-12 to FR-14). Radiologists and technologists; only radiologists can open results."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import Any

from nicegui import ui

from mii.db.session import session_scope
from mii.domain.access import Role, Screen, allowed
from mii.domain.triage import Tier
from mii.domain.worklist import DATE_WINDOWS, STATUSES, Row, filter_rows
from mii.services import models_registry, worklist
from mii.web.components import TIER_COLOUR, probability_bar, tier_badge, tier_icon_svg
from mii.web.theme import T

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
                all_rows = worklist.rows(db)
                analysing = worklist.in_progress_count(db)
                mv = models_registry.active(db)
                thresholds = (mv.t_low, mv.t_high) if mv else (0.165, 0.504)
            unread = [r for r in all_rows if not r.reviewed]
            shown = filter_rows(
                all_rows, tier=state["tier"], status=state["status"], window=state["window"], search=state["search"]
            )
            state["shown"] = shown
            state["sel"] = min(state["sel"], max(len(shown) - 1, 0))
            with ui.row().classes("gap-4 w-full"):
                for tier in Tier:
                    n = sum(1 for r in unread if r.tier is tier)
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
                for i, r in enumerate(shown):
                    _row(r, selected=i == state["sel"], can_read=can_read, thresholds=thresholds)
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


def _row(r: Row, *, selected: bool, can_read: bool, thresholds: tuple[float, float]) -> None:
    style = f"background:{T['pine_s']};border-radius:18px" if selected else ""
    fg = T[TIER_COLOUR[r.tier][0]]
    with ui.row().classes("w-full items-center px-3 py-2").style(style).mark(f"row-{r.case_code}"):
        with ui.element("div").classes("w-40"):
            tier_badge(r.tier)
        ui.label(r.case_code).classes("w-28 font-bold")
        ui.label(r.patient_code).classes("w-36")
        with ui.row().classes("w-56 items-center gap-3 no-wrap"):
            ui.label(f"{r.probability:.2f}").classes("font-bold text-lg").style(f"color:{fg}")
            with ui.element("div").classes("w-28"):
                probability_bar(r.probability, *thresholds)
        ui.label(r.exam_date.isoformat()).classes("w-28")
        ui.label("Reviewed" if r.reviewed else "Awaiting read").classes("w-32").style(f"color:{T['ink2']}")
        if can_read:
            ui.button("Open", on_click=lambda c=r.case_id: ui.navigate.to(reading_path(c))).props("outline dense")
