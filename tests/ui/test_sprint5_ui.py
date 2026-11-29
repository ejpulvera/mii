"""W7 history, W8 model card, W9 administration and W10 report in NiceGUI's simulated browser."""

from __future__ import annotations

import uuid
from collections.abc import Callable

import pytest
from nicegui import ui
from nicegui.testing import User

from mii.db.session import session_scope
from mii.domain.access import Role
from mii.services import review
from mii.services.auth import create_user, find_user
from mii.services.cases import get_case

PASSWORD = "correct horse battery"


@pytest.fixture
def world(analysed: Callable[..., str]) -> dict[str, str]:
    with session_scope() as s:
        for email, role in (
            ("r@clinic.example", Role.RADIOLOGIST),
            ("a@clinic.example", Role.ADMINISTRATOR),
            ("b@clinic.example", Role.ADMINISTRATOR),
            ("d@clinic.example", Role.MODEL_DEVELOPER),
            ("t@clinic.example", Role.TECHNOLOGIST),
        ):
            create_user(s, email=email, full_name=email[0].upper() + ". Test", role=role, password=PASSWORD)
    case_id = analysed("PT-2026-0801", right=0.9289)
    with session_scope() as s:
        rad = find_user(s, "r@clinic.example")
        assert rad is not None
        review.accept(s, get_case(s, case_id), by=rad.user_id, birads="4B")
    return {"case": case_id}


async def sign_in(user: User, email: str) -> None:
    await user.open("/login")
    user.find("E-mail").type(email)
    user.find("Password").type(PASSWORD)
    user.find(kind=ui.button, content="Sign in").click()
    await user.should_see("Sign out")


@pytest.mark.parametrize("email", ["r@clinic.example", "a@clinic.example", "d@clinic.example", "t@clinic.example"])
async def test_model_card_for_every_role(user: User, world: dict[str, str], email: str) -> None:
    await sign_in(user, email)
    await user.open("/model")
    await user.should_see("mii-cbis-3.0")
    await user.should_see("t_low 0.165 · t_high 0.504")
    await user.should_see("Research prototype; not a cleared medical device.")


async def test_history_shows_the_finalised_case(user: User, world: dict[str, str]) -> None:
    await sign_in(user, "r@clinic.example")
    await user.open("/history")
    await user.should_see("PT-2026-0801")
    await user.should_see("Agreed")
    await user.should_see("BI-RADS 4B")  # the reader's own category, kept for every accepted case too
    await user.should_see(marker="history-stats")


async def test_report_is_signed_after_review(user: User, world: dict[str, str]) -> None:
    await sign_in(user, "r@clinic.example")
    await user.open(f"/report/{world['case']}")
    await user.should_see("MII screening report")
    await user.should_see("Accepted by reader")
    user.find(marker="impression").type("Irregular density, right breast. Recommend biopsy.")
    user.find(marker="sign-report").click()
    await user.should_see("Signed and saved.", retries=50)
    from mii.services import reports

    with session_scope() as s:
        rep = reports.latest(s, uuid.UUID(world["case"]))
    assert rep is not None and "biopsy" in rep.impression
    r = await user.http_client.get(f"/media/reports/{rep.report_id}.pdf")
    assert r.status_code == 200 and r.content.startswith(b"%PDF")


async def test_technologist_cannot_download_reports(user: User, world: dict[str, str]) -> None:
    await sign_in(user, "t@clinic.example")
    assert (await user.http_client.get(f"/media/reports/{uuid.uuid4()}.pdf")).status_code == 403


async def test_admin_invites_and_proposes(user: User, world: dict[str, str]) -> None:
    await sign_in(user, "a@clinic.example")
    await user.should_see("Users")
    await user.should_see(marker="user-r@clinic.example")
    await user.should_see(marker="current-thresholds")
    user.find(kind=ui.button, content="Invite user").click()
    await user.should_see(marker="invite-dialog")
    user.find("Full name").type("New Reader")
    user.find("E-mail").type("new@clinic.example")
    user.find(kind=ui.button, content="Create account").click()
    await user.should_see("Temporary password (shown once)")
    with session_scope() as s:
        assert find_user(s, "new@clinic.example") is not None
    user.find("New t_low").elements.pop().value = 0.15
    user.find("Reason (e.g. local calibration study)").type("Local calibration study, 400 exams.")
    user.find(marker="propose").click()
    await user.should_see(marker="pending-change")
    await user.should_see("You proposed this; another administrator must decide.")
