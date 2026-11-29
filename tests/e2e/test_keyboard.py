"""TC-28: the two daily journeys done with the keyboard only (Tab, Enter, Space, arrows and the shortcuts).

No mouse clicks and no Playwright fill(): the tests move focus with Tab and type, as a keyboard user would.
Runs after test_journey.py (the model is already active).
"""

from __future__ import annotations

import re

from a11y import assert_accessible
from e2e_support import ACCOUNTS, PASSWORD, Live
from playwright.sync_api import Page, expect

FOCUSED = """() => {
  const e = document.activeElement;
  if (!e || e === document.body) return '';
  const field = e.closest('.q-field');
  const fieldLabel = field ? (field.querySelector('.q-field__label') || {}).innerText || '' : '';
  return [e.getAttribute('aria-label') || '', fieldLabel, e.innerText || ''].map(t => t.trim());
}"""


def tab_to(page: Page, name: str, limit: int = 80) -> None:
    """Press Tab until the focused control is named `name` (its aria-label, field label or text); fails if it
    can't be reached."""
    seen = []
    for _ in range(limit):
        page.keyboard.press("Tab")
        focused = page.evaluate(FOCUSED)
        if name in focused:  # exact match: a container whose text includes the name doesn't count
            return
        seen.append(focused)
    raise AssertionError(f"'{name}' can't be reached with the Tab key; focus went to: {seen[:40]}")


def keyboard_sign_in(page: Page, who: str) -> None:
    page.goto("/logout")
    tab_to(page, "E-mail")
    page.keyboard.type(ACCOUNTS[who][0])
    tab_to(page, "Password")
    page.keyboard.type(PASSWORD)
    page.keyboard.press("Enter")
    expect(page.get_by_role("button", name="Sign out")).to_be_visible()


def test_technologist_registers_and_analyses_with_the_keyboard(page: Page, live: Live) -> None:
    keyboard_sign_in(page, "technologist")
    expect(page).to_have_url(re.compile("/cases/new$"))
    tab_to(page, "Patient code")
    page.keyboard.type("PT-2026-0902")
    tab_to(page, "Birth year")
    page.keyboard.type("1965")
    tab_to(page, "Referring clinic or screening site")
    page.keyboard.type("Cebu screening site 2")
    tab_to(page, "Save draft")
    page.keyboard.press("Enter")
    # the new-case form already shows a disabled Run analysis, so wait for the images page itself
    expect(page).to_have_url(re.compile(r"/cases/[^/]+/images$"))
    expect(page.get_by_role("button", name="Run analysis")).to_be_visible()
    for slot in ("R-CC", "L-CC", "R-MLO", "L-MLO"):
        page.locator("body").focus()
        tab_to(page, f"Add {slot}")
        with page.expect_file_chooser() as chooser:
            page.keyboard.press("Enter")
        chooser.value.set_files(live.image(f"{slot}.png"))
        expect(page.get_by_role("button", name=f"Remove {slot}")).to_be_visible()
    page.locator("body").focus()
    tab_to(page, "Run analysis")
    page.keyboard.press("Enter")
    expect(page.get_by_text("Analysis completed")).to_be_visible(timeout=90_000)


def test_radiologist_overrides_with_the_keyboard(page: Page) -> None:
    keyboard_sign_in(page, "radiologist")
    expect(page).to_have_url(re.compile("/worklist$"))
    expect(page.get_by_text("PT-2026-0902")).to_be_visible()
    page.keyboard.press("Enter")  # opens the top (worst-first) case
    expect(page).to_have_url(re.compile("/read/"))
    expect(page.get_by_text("High priority").first).to_be_visible()
    page.keyboard.press("o")
    dialog = page.get_by_role("dialog")
    expect(dialog).to_be_visible()
    tab_to(page, "Intermediate")
    page.keyboard.press("Enter")
    tab_to(page, "BI-RADS category")
    page.keyboard.press("Enter")
    expect(page.get_by_role("listbox")).to_be_visible()
    page.keyboard.press("ArrowDown")
    page.keyboard.press("ArrowDown")
    page.keyboard.press("Enter")
    expect(page.get_by_role("listbox")).to_be_hidden()
    expect(dialog.locator(".q-select")).to_contain_text(" · ")  # a category such as "1 · negative" is chosen
    tab_to(page, "Reason (required)")
    page.keyboard.type("Asymmetry looks benign on comparison with the prior exam.")
    expect(page.get_by_role("button", name="Save override")).to_be_enabled()
    tab_to(page, "Save override")
    page.keyboard.press("Enter")
    expect(page).to_have_url(re.compile("/worklist$"))  # the next awaiting case, or the worklist when none is left
    page.goto("/history")
    row = page.locator(".mii-tr").filter(has_text="PT-2026-0902")
    expect(row).to_contain_text("Intermediate")
    expect(row).to_contain_text("Override")


def test_shortcuts_keep_working_after_a_filter_is_used(page: Page) -> None:
    """J/K, ? and Enter work after a chip or a drop-down filter has been clicked; the numbers follow the filter."""
    keyboard_sign_in(page, "radiologist")
    page.get_by_label("Status").click()
    page.get_by_role("option", name="Reviewed", exact=True).click()
    expect(page.get_by_role("listbox")).to_be_hidden()
    rows = page.locator(".mii-tr")
    expect(rows.filter(has_text="PT-2026-0901")).to_be_visible()
    expect(rows.filter(has_text="PT-2026-0902")).to_be_visible()
    stats = page.locator(".mii-stat")
    expect(stats.filter(has_text="High")).to_contain_text("reviewed")
    total = sum(int(stats.nth(i).locator("b").inner_text()) for i in range(3))
    assert total == rows.count() - 1  # the three tier numbers add up to the rows shown (less the header)
    selected = page.locator(".mii-tr.sel")
    first = selected.inner_text().split()[1]  # the case code
    page.keyboard.press("j")
    expect(selected).not_to_contain_text(first)  # the highlight moves; it isn't stuck on the first row
    page.keyboard.press("k")
    expect(selected).to_contain_text(first)
    page.get_by_role("button", name=re.compile("^All")).click()  # a clicked chip keeps focus in Chrome
    page.keyboard.press("j")
    expect(selected).not_to_contain_text(first)
    page.keyboard.press("?")
    expect(page.get_by_role("dialog")).to_contain_text("Keyboard shortcuts")
    assert_accessible(page, "Shortcuts help")
    page.keyboard.press("Escape")
    expect(page.get_by_role("dialog")).to_be_hidden()
    page.keyboard.press("Enter")
    expect(page).to_have_url(re.compile("/read/"))
