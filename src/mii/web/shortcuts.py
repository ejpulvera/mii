"""Keyboard shortcuts for the worklist and the case result (J, K, Enter, A, O, H, R, 1-4, +/-, ?).

NiceGUI's ui.keyboard ignores every key while a button has focus, and Chrome on a Mac leaves focus on a button
after it is clicked (a filter chip, Open, Sign out), so the shortcuts stopped after the first click. This listener
steps aside only while someone is typing in a text field, or a dialog or a drop-down list is open; Enter on a
focused button or link keeps its usual meaning.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from nicegui import ui

from mii.web.components import kbd_html

KEYS_JS = """
(() => {
  if (window.miiKeys) return;
  window.miiKeys = true;
  document.addEventListener('keydown', (e) => {
    if (e.defaultPrevented || e.ctrlKey || e.metaKey || e.altKey || e.repeat && e.key === 'Enter') return;
    const t = e.target || document.body;
    const tag = (t.tagName || '').toLowerCase();
    // a closed drop-down list keeps focus in a hidden, read-only input: that is not typing
    const list = t.classList.contains('q-select__focus-target') || t.getAttribute('role') === 'combobox';
    const typing = (tag === 'input' && !t.readOnly && !list) || tag === 'textarea' || t.isContentEditable;
    if (typing) return;
    if (document.querySelector('.q-dialog, .q-menu')) return;
    const control = tag === 'button' || tag === 'a' || ['button', 'link'].includes(t.getAttribute('role'));
    if ((control || list) && (e.key === 'Enter' || e.key === ' ')) return;
    if (list) { e.preventDefault(); e.stopPropagation(); t.blur(); }  // or Quasar reopens the list
    emitEvent('mii_key', {key: e.key});
  }, true);
})();
"""

ALL = [
    ("J / K", "next / previous case"),
    ("Enter", "open the selected case"),
    ("H", "heat-map on or off"),
    ("+ / −", "zoom in or out"),
    ("1–4", "switch views"),
    ("R", "reveal the result (read-then-reveal)"),
    ("A", "accept the tier (after choosing BI-RADS)"),
    ("O", "override the tier"),
    ("?", "this list"),
]


def on_key(handler: Callable[[str], None]) -> None:
    """Call handler with the key (lower-case letters; 'enter', '?', '+', '-', digits) on this page."""
    ui.add_body_html(f"<script>{KEYS_JS}</script>")

    def receive(e: Any) -> None:
        key = str((e.args or {}).get("key", ""))
        handler(key.lower())

    ui.on("mii_key", receive)


def show_help() -> None:
    with ui.dialog() as dialog, ui.card().classes("mii-card p-8 w-[30rem] max-w-full gap-3").mark("shortcuts"):
        ui.label("Keyboard shortcuts").classes("text-[22px] font-bold").props('role="heading" aria-level="2"')
        ui.html(
            '<dl style="display:grid;grid-template-columns:90px 1fr;gap:12px 16px;align-items:center">'
            + "".join(f"<dt>{kbd_html(k)}</dt><dd>{v}</dd>" for k, v in ALL)
            + "</dl>"
        ).classes("w-full")
        ui.label("Shortcuts pause while you type in a field. Esc closes.").classes("text-[13px] mii-muted mt-2")
        ui.button("Close", on_click=dialog.close).classes("mii-quiet self-end")
    dialog.open()
