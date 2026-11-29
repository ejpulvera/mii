"""The whole MII workflow in a real browser, one role after another, with an axe scan of every screen (TC-28).

The tests run in file order and share one live app: the developer activates the model, the technologist registers
and analyses a case, the radiologist reads it and signs the report, and the administrator exports the results.
"""

from __future__ import annotations

import re

from a11y import assert_accessible
from e2e_support import Live, sign_in
from playwright.sync_api import Page, expect

CASE: dict[str, str] = {}


def test_model_developer_validates_and_activates_the_bundle(page: Page) -> None:
    sign_in(page, "developer")
    expect(page).to_have_url(re.compile("/models$"))
    assert_accessible(page, "W8b model versions (before)")
    page.get_by_role("button", name="Validate and activate this bundle").click()
    expect(page.get_by_text("passed").first).to_be_visible(timeout=60_000)
    assert_accessible(page, "W8b model versions (active)")


def test_technologist_registers_a_case_and_runs_the_analysis(page: Page, live: Live) -> None:
    sign_in(page, "technologist")
    expect(page).to_have_url(re.compile("/cases/new$"))
    assert_accessible(page, "W3 new case")
    page.get_by_label("Patient code").fill("PT-2026-0901")
    page.get_by_label("Birth year").fill("1971")
    page.get_by_label("Referring clinic or screening site").fill("Cebu screening site 2")
    page.get_by_role("button", name="Save draft").click()
    expect(page).to_have_url(re.compile(r"/cases/[^/]+/images$"))  # the form has look-alike tiles and buttons
    expect(page.locator(".mii-drop input[type=file]")).to_have_count(4)
    for name in ["R-CC.png", "L-CC.png", "R-MLO.png", "L-MLO.png"]:
        slot = name[:-4]
        page.locator(".mii-drop", has_text=f"Drop {slot} here").locator("input[type=file]").set_input_files(
            live.image(name)
        )
        expect(page.get_by_role("button", name=f"Remove {slot}")).to_be_visible()
    assert_accessible(page, "W3 images uploaded")
    page.get_by_role("button", name="Run analysis").click()
    expect(page.get_by_text("Analysis completed")).to_be_visible(timeout=90_000)
    assert_accessible(page, "W4 analysis completed")


def test_radiologist_reads_accepts_and_signs_the_report(page: Page) -> None:
    sign_in(page, "radiologist")
    expect(page).to_have_url(re.compile("/worklist$"))
    expect(page.get_by_text("PT-2026-0901")).to_be_visible()
    assert_accessible(page, "W2 worklist")
    page.keyboard.press("Enter")
    expect(page).to_have_url(re.compile("/read/"))
    CASE["id"] = page.url.rsplit("/", 1)[-1]
    expect(page.get_by_text("High priority").first).to_be_visible()
    assert_accessible(page, "W5 case result")
    page.keyboard.press("o")
    expect(page.get_by_role("dialog")).to_be_visible()
    assert_accessible(page, "W6 override dialog")
    page.keyboard.press("Escape")
    expect(page.get_by_role("dialog")).to_be_hidden()
    page.keyboard.press("a")  # refused: every accepted case carries the reader's own BI-RADS category
    expect(page.get_by_text("Choose your BI-RADS category first").first).to_be_visible()
    page.get_by_role("option", name="4B · moderate suspicion").click()
    expect(page.get_by_role("listbox")).to_be_hidden()
    assert_accessible(page, "W5 BI-RADS chosen")
    page.keyboard.press("a")  # the shortcut still works right after choosing from the list
    expect(page).to_have_url(re.compile("/worklist$"))  # accepted; no other case is waiting
    page.goto(f"/read/{CASE['id']}")
    expect(page.get_by_role("button", name="Generate report (PDF)")).to_be_visible()
    page.get_by_role("button", name="Generate report (PDF)").click()
    expect(page).to_have_url(re.compile(f"/report/{CASE['id']}$"))
    assert_accessible(page, "W10 report")
    page.get_by_role("textbox").first.fill("Irregular density, right breast. Recommend diagnostic work-up.")
    with page.expect_download(timeout=60_000) as download:
        page.get_by_role("button", name="Sign and save PDF").click()
    pdf = open(download.value.path(), "rb").read()  # noqa: SIM115
    assert pdf.startswith(b"%PDF")
    page.goto("/history")
    expect(page.get_by_text("PT-2026-0901")).to_be_visible()
    assert_accessible(page, "W7 history")
    page.goto("/model")
    expect(page.get_by_text("Limitations")).to_be_visible()
    assert_accessible(page, "W8 model card")


def test_administrator_exports_de_identified_results(page: Page) -> None:
    sign_in(page, "administrator")
    expect(page).to_have_url(re.compile("/admin$"))
    assert_accessible(page, "W9 administration")
    with page.expect_download() as download:
        page.get_by_role("button", name="Export results CSV").click()
    csv = open(download.value.path(), encoding="utf-8").read()  # noqa: SIM115
    assert "case_hash" in csv.splitlines()[0]
    assert "PT-2026-0901" not in csv and CASE["id"] not in csv
    page.get_by_role("button", name="Invite user").click()
    expect(page.get_by_role("dialog")).to_be_visible()
    assert_accessible(page, "W9 invite dialog")


def test_sign_in_page_and_refused_screens(page: Page) -> None:
    page.goto("/logout")
    assert_accessible(page, "W1 sign in")
    sign_in(page, "technologist")
    response = page.goto("/admin")
    assert response is not None and response.status == 403
    assert_accessible(page, "403 page")
