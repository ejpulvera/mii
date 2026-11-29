"""W2 worklist, W5 viewer, W5b read-then-reveal and W6 override in NiceGUI's simulated browser."""

from __future__ import annotations

import uuid
from collections.abc import Callable

import pytest
from nicegui import ui
from nicegui.testing import User

from mii.db.models import User as Account
from mii.db.session import session_scope
from mii.domain.access import Role
from mii.services import review
from mii.services.auth import create_user, find_user
from mii.services.cases import get_case

PASSWORD = "correct horse battery"


@pytest.fixture
def cases(analysed: Callable[..., str]) -> dict[str, str]:
    with session_scope() as s:
        create_user(s, email="r@clinic.example", full_name="R. Santos", role=Role.RADIOLOGIST, password=PASSWORD)
        create_user(s, email="t@clinic.example", full_name="T. Reyes", role=Role.TECHNOLOGIST, password=PASSWORD)
    return {
        "high": analysed("PT-2026-0401", right=0.9289),
        "low": analysed("PT-2026-0402", left=0.1221),
        "mid": analysed("PT-2026-0403", left=0.3970),
    }


async def sign_in(user: User, email: str, landing: str) -> None:
    await user.open("/login")
    user.find("E-mail").type(email)
    user.find("Password").type(PASSWORD)
    user.find(kind=ui.button, content="Sign in").click()
    await user.should_see(landing)


async def test_worklist_orders_and_shows_low(user: User, cases: dict[str, str]) -> None:
    await sign_in(user, "r@clinic.example", "Triage worklist")
    await user.should_see("PT-2026-0401")
    await user.should_see("PT-2026-0402")  # Low stays visible
    await user.should_see("Low-priority cases stay on the list and must be read.")
    await user.should_see(marker="high-badge")
    with user:
        rows = [el for el in user.find(kind=ui.element).elements if any(m.startswith("row-") for m in el._markers)]
        codes = [next(m for m in el._markers if m.startswith("row-")) for el in rows]
    assert len(codes) == 3 and codes[0] != codes[-1]


def _stat(user: User, tier: str) -> str:
    """The number on a W2 stat card."""
    with user:
        html = next(iter(user.find(marker=f"stat-{tier}").elements)).default_slot.children[0]
    return html.content.split("<b>")[1].split("</b>")[0]


async def test_stat_numbers_follow_the_filters(user: User, cases: dict[str, str]) -> None:
    await sign_in(user, "r@clinic.example", "Triage worklist")
    assert [_stat(user, t) for t in ("High", "Intermediate", "Low")] == ["1", "1", "1"]
    user.find(marker="search").type("0402")
    await user.should_not_see("PT-2026-0401", retries=20)
    assert [_stat(user, t) for t in ("High", "Intermediate", "Low")] == ["0", "0", "1"]
    user.find(marker="search").clear()
    await user.should_see("PT-2026-0401", retries=20)
    with session_scope() as s:
        rad = find_user(s, "r@clinic.example")
        assert rad is not None
        review.accept(s, get_case(s, uuid.UUID(cases["high"])), by=rad.user_id, birads="4B")
    next(iter(user.find(marker="filter-status").elements)).set_value("Reviewed")
    await user.should_see("reviewed")
    assert [_stat(user, t) for t in ("High", "Intermediate", "Low")] == ["1", "0", "0"]


async def test_open_result_and_accept(user: User, cases: dict[str, str]) -> None:
    await sign_in(user, "r@clinic.example", "Triage worklist")
    await user.open(f"/read/{cases['high']}")
    await user.should_see("High priority")
    await user.should_see("0.93")
    await user.should_see("calibrated probability, right breast")
    await user.should_see("2 views · decision support, not a diagnosis")
    await user.should_see("Model mii-cbis-3.0 · 96 features · 4.6 s")
    await user.should_see("It is not an outline of a lesion.")
    await user.should_see(marker="share-DenseNet121")
    accept_btn = next(iter(user.find(marker="accept").elements))
    assert "disable" in accept_btn.props  # the reader's own BI-RADS comes first
    next(iter(user.find(marker="birads").elements)).set_value("4B")
    assert "disable" not in accept_btn.props
    user.find(marker="accept").click()
    await user.should_see("Intermediate priority")  # J-order: the next awaiting case opens (PT-2026-0403)
    with session_scope() as s:
        rv = review.get_review(s, uuid.UUID(cases["high"]))
    assert rv is not None and (rv.decision, rv.birads) == ("accept", "4B")


async def test_override_needs_all_fields(user: User, cases: dict[str, str]) -> None:
    await sign_in(user, "r@clinic.example", "Triage worklist")
    await user.open(f"/read/{cases['mid']}")
    await user.should_see("Intermediate priority")
    user.find(marker="override").click()
    await user.should_see(marker="override-dialog")
    save = user.find(marker="save-override").elements.pop()
    assert "disable" in save.props
    user.find(marker="override-tier").elements.pop().value = "High"
    user.find(marker="override-birads").elements.pop().value = "4B"
    assert "disable" in save.props
    user.find(marker="override-reason").type("New focal asymmetry compared with prior exam.")
    await user.should_not_see("Give a reason")
    assert "disable" not in save.props


async def test_read_then_reveal_hides_the_result(user: User, cases: dict[str, str]) -> None:
    with session_scope() as s:
        account = find_user(s, "r@clinic.example")
        assert isinstance(account, Account)
        account.read_then_reveal = True
        s.add(account)
    await sign_in(user, "r@clinic.example", "Triage worklist")
    await user.open(f"/read/{cases['high']}")
    await user.should_see("Result hidden while you read")
    await user.should_not_see("High priority")
    user.find(kind=ui.button, content="Reveal").click()
    await user.should_see("High priority")


async def test_technologist_sees_uploads_but_not_results_or_heatmaps(user: User, cases: dict[str, str]) -> None:
    """W3 shows the technologist the images they uploaded; results and heat-maps stay with radiologists."""
    await sign_in(user, "t@clinic.example", "Case details")
    assert (await user.http_client.get(f"/read/{cases['high']}")).status_code == 403
    with session_scope() as s:
        from mii.services.cases import case_images

        image_id = str(case_images(s, uuid.UUID(cases["high"]))[0].image_id)
    assert (await user.http_client.get(f"/media/images/{image_id}.png")).status_code == 200
    assert (await user.http_client.get(f"/media/heatmaps/{image_id}.png")).status_code == 403


async def test_radiologist_gets_image_and_heatmap(user: User, cases: dict[str, str]) -> None:
    await sign_in(user, "r@clinic.example", "Triage worklist")
    with session_scope() as s:
        from mii.services.cases import case_images

        image_id = str(case_images(s, uuid.UUID(cases["high"]))[0].image_id)
    for kind in ("images", "heatmaps"):
        r = await user.http_client.get(f"/media/{kind}/{image_id}.png")
        assert r.status_code == 200 and r.content.startswith(b"\x89PNG"), kind
        assert r.headers["cache-control"] == "no-store"
    assert (await user.http_client.get("/media/images/not-an-id.png")).status_code == 404
