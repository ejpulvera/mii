"""The wireframe layout holds at common screen sizes: nothing makes the page scroll sideways, and the sidebar is
either shown (wide screens) or behind the menu button (narrow ones). Runs after test_journey.py."""

from __future__ import annotations

import pytest
from e2e_support import sign_in
from playwright.sync_api import Page, expect

SIZES = [(1920, 1080), (1440, 900), (1366, 768), (1024, 768), (768, 1024), (390, 844)]
SCREENS = {
    "radiologist": ["/worklist", "/history", "/model"],
    "technologist": ["/cases/new", "/worklist"],
    "administrator": ["/admin"],
    "developer": ["/models"],
}


@pytest.mark.parametrize(("width", "height"), SIZES)
def test_no_sideways_scrolling(page: Page, width: int, height: int) -> None:
    page.set_viewport_size({"width": width, "height": height})
    for who, paths in SCREENS.items():
        sign_in(page, who)
        for path in paths:
            page.goto(path)
            expect(page.get_by_role("heading", level=1)).to_be_visible()
            overflow = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            assert overflow <= 1, f"{who} {path} at {width}px scrolls sideways by {overflow}px"
            menu = page.get_by_role("button", name="Open menu")
            if width >= 1024:
                expect(page.get_by_role("navigation", name="Main")).to_be_visible()
                expect(menu).to_be_hidden()
            else:
                expect(menu).to_be_visible()
