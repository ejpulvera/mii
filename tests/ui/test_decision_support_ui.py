"""TC-31 (NFR-07): the decision-support statement is on every screen (the PDF report is checked in reports.feature)."""

from __future__ import annotations

import pytest
from nicegui import ui
from nicegui.testing import User
from sqlalchemy import Engine

from mii.db.session import session_scope
from mii.domain.access import Role, allowed
from mii.services.auth import create_user
from mii.web import guard

PASSWORD = "correct horse battery"
STATEMENT = "Decision support only. The radiologist makes the final call."


async def test_sign_in_page_says_decision_support(user: User, db: Engine) -> None:
    await user.open("/login")
    await user.should_see("For clinical decision support only. Not a diagnosis.")


@pytest.mark.parametrize("role", list(Role))
async def test_every_screen_of_every_role_says_decision_support(
    user: User, db: Engine, analysed: object, role: Role
) -> None:
    case_id = analysed("PT-2026-0101", right=0.93)  # type: ignore[operator]
    with session_scope() as s:
        create_user(s, email="u@clinic.example", full_name="U. Ser", role=role, password=PASSWORD)
    await user.open("/login")
    user.find("E-mail").type("u@clinic.example")
    user.find("Password").type(PASSWORD)
    user.find(kind=ui.button, content="Sign in").click()
    await user.should_see("Sign out")
    paths = [p for screen, p in guard.PATHS.items() if allowed(role, screen)]
    if role is Role.RADIOLOGIST:
        paths += [f"/read/{case_id}"]
    for path in paths:
        await user.open(path)
        await user.should_see(STATEMENT)
