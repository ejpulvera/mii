"""The page frame of the wireframes (SRS v4, W2-W10): a floating sidebar with the M2 logo, the role's screens, the
decision-support note and the signed-in user; the page title, subtitle and main action on top of the content.

Below 1024 px wide the sidebar becomes a drawer opened from a slim top bar, and the multi-column layouts stack.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from html import escape
from typing import Any
from weakref import WeakKeyDictionary

from nicegui import ui
from nicegui.client import Client

from mii.domain.access import Role, Screen, allowed
from mii.web.components import initials, logo_svg, nav_icon_svg
from mii.web.theme import T

STATEMENT = "Decision support only. The radiologist makes the final call."
ROLE_LABEL = {
    Role.TECHNOLOGIST: "Radiologic technologist",
    Role.RADIOLOGIST: "Radiologist",
    Role.ADMINISTRATOR: "Administrator",
    Role.MODEL_DEVELOPER: "Model developer",
}
NAV = [
    (Screen.WORKLIST, "Worklist", "worklist"),
    (Screen.REGISTER_CASE, "New case", "new"),
    (Screen.HISTORY, "Case history", "history"),
    (Screen.MODEL_CARD, "Model card", "card"),
    (Screen.MODEL_ADMIN, "Model versions", "models"),
    (Screen.ADMIN, "Admin", "admin"),
]


@dataclass
class Head:
    sub: ui.label
    actions: ui.row


_heads: WeakKeyDictionary[Client, Head] = WeakKeyDictionary()


def head() -> Head:
    """The current page's title area, to set the subtitle or add the main action after the frame is drawn."""
    return _heads[ui.context.client]


@contextmanager
def actions() -> Iterator[None]:
    with head().actions:
        yield


def frame(
    *,
    title: str,
    sub: str,
    role: Role,
    name: str,
    paths: dict[Screen, str],
    active: Screen | None,
    badge: Callable[[], None] | None = None,
) -> Head:
    """Sidebar plus title area. `badge` draws the live count next to Worklist (FR-14)."""
    drawer = (
        ui.left_drawer(value=None, fixed=True)  # None: open on wide screens, closed (and toggled) on narrow ones
        .props(":breakpoint=1023 :width=256")
        .classes("p-0")
    )
    with drawer, ui.element("nav").classes("mii-side").props('aria-label="Main"'):
        ui.html(
            f'<a class="mii-brand" href="{paths[Screen.MODEL_CARD]}">{logo_svg(42)}'
            "<span><b>MII</b><small>says “M2”</small></span></a>"
        )
        for screen, label, icon in NAV:
            if not allowed(role, screen):
                continue
            on = screen is active
            colour = T["pine"] if on else T["ink2"]
            with (
                ui.link(target=paths[screen])
                .classes("mii-nav" + (" on" if on else ""))
                .props('aria-current="page"' if on else "")
            ):
                ui.html(nav_icon_svg(icon, colour))
                ui.label(label)
                if screen is Screen.WORKLIST and badge is not None:
                    badge()
        ui.element("div").classes("grow")
        ui.label(STATEMENT).classes("mii-note")
        with ui.row().classes("items-center no-wrap gap-3 px-1 pt-3"):
            ui.html(f'<span class="mii-avatar">{escape(initials(name))}</span>')
            with ui.column().classes("gap-0 min-w-0"):
                ui.label(name).classes("font-bold text-sm truncate")
                ui.label(ROLE_LABEL[role]).classes("text-xs mii-faint")
        ui.button("Sign out", icon="logout", on_click=lambda: ui.navigate.to("/logout")).props(
            "flat dense no-caps"
        ).classes("mii-small self-start mt-1").style(f"color:{T['ink2']};min-height:32px")

    with (
        ui.header()
        .classes("mii-topbar items-center gap-3 px-4 py-2")
        .style(f"background:rgba(255,255,255,.92);color:{T['ink']};box-shadow:0 2px 10px rgba(30,43,51,.06)")
    ):
        ui.button(icon="menu", on_click=drawer.toggle).props('flat round aria-label="Open menu"').style(
            f"color:{T['ink']};min-height:40px;padding:0"
        )
        ui.html(f'{logo_svg(30)}<b style="font-size:18px;margin-left:8px">MII</b>').classes("flex items-center")

    with ui.element("header").classes("mii-pagehead"):
        with ui.column().classes("gap-0 min-w-0"):
            ui.label(title).classes("mii-title").props('role="heading" aria-level="1"')
            sub_label = ui.label(sub).classes("mii-sub")
            if not sub:
                sub_label.set_visibility(False)
        row = ui.row().classes("items-center gap-3")
    h = Head(sub_label, row)
    _heads[ui.context.client] = h
    return h


def set_sub(text: str) -> None:
    h = head()
    h.sub.text = text
    h.sub.set_visibility(bool(text))


def card(classes: str = "", *, glass: bool = False) -> Any:
    return ui.element("section").classes(("mii-glass " if glass else "mii-card ") + classes)


def table_head(cols: str, heads: list[str], *, min_width: int = 0) -> None:
    with ui.element("div").classes("mii-tr head").style(_grid(cols, min_width)):
        for h in heads:
            ui.label(h)


def _grid(cols: str, min_width: int) -> str:
    return f"--cols:{cols};" + (f"--minw:{min_width}px;" if min_width else "")


def table_row(cols: str, *, min_width: int = 0, classes: str = "") -> Any:
    return ui.element("div").classes(f"mii-tr {classes}").style(_grid(cols, min_width))
