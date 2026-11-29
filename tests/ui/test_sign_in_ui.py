"""UI tests in NiceGUI's simulated browser: TC-01 (sign-in), TC-02 (403 by role), TC-03 (idle lock)."""

from __future__ import annotations

from datetime import timedelta

import pytest
from nicegui import ui
from nicegui.testing import User
from sqlalchemy import Engine, func, select

from mii.db.models import AuditLog
from mii.db.session import session_scope
from mii.domain.access import Role, Screen, allowed
from mii.services.auth import GENERIC_FAILURE, create_user
from mii.web import guard

PASSWORD = "correct horse battery"
EMAIL = {role: f"{role.value}@clinic.example" for role in Role}


@pytest.fixture
def accounts(db: Engine) -> None:
    with session_scope() as s:
        for role, email in EMAIL.items():
            create_user(s, email=email, full_name=f"Test {role.value}", role=role, password=PASSWORD)


async def sign_in(user: User, email: str, password: str = PASSWORD) -> None:
    await user.open("/login")
    user.find("E-mail").type(email)
    user.find("Password").type(password)
    user.find(kind=ui.button, content="Sign in").click()


def audit_count(action: str) -> int:
    with session_scope() as s:
        return int(s.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.action == action)) or 0)


@pytest.mark.usefixtures("accounts")
async def test_signed_out_visitors_go_to_sign_in(user: User) -> None:
    await user.open("/worklist")
    await user.should_see("Use your clinic account.")


@pytest.mark.usefixtures("accounts")
async def test_radiologist_lands_on_the_worklist(user: User) -> None:
    await sign_in(user, EMAIL[Role.RADIOLOGIST])
    await user.should_see("Triage worklist")
    assert audit_count("sign_in") == 1


@pytest.mark.usefixtures("accounts")
async def test_wrong_password_shows_the_generic_error(user: User) -> None:
    await sign_in(user, EMAIL[Role.RADIOLOGIST], "not the right password")
    await user.should_see(GENERIC_FAILURE)
    await user.should_not_see("Triage worklist")


@pytest.mark.usefixtures("accounts")
@pytest.mark.parametrize("role", list(Role))
async def test_each_role_gets_exactly_its_screens(user: User, role: Role) -> None:
    await sign_in(user, EMAIL[role])
    await user.should_see("Sign out")
    for screen, path in guard.PATHS.items():
        response = await user.http_client.get(path, follow_redirects=False)
        expected = 200 if allowed(role, screen) else 403
        assert response.status_code == expected, (role, screen, response.status_code)
    api = await user.http_client.get("/api/v1/audit")
    assert api.status_code == (200 if allowed(role, Screen.ADMIN) else 403)


async def test_api_needs_sign_in(user: User, db: Engine) -> None:
    await user.open("/login")
    assert (await user.http_client.get("/api/v1/me")).status_code == 401


@pytest.mark.usefixtures("accounts")
async def test_idle_session_returns_to_sign_in(user: User, monkeypatch: pytest.MonkeyPatch) -> None:
    await sign_in(user, EMAIL[Role.RADIOLOGIST])
    await user.should_see("Triage worklist")
    later = guard.now() + timedelta(minutes=15)
    monkeypatch.setattr(guard, "now", lambda: later)
    await user.open("/worklist")
    await user.should_see("You were signed out after 15 minutes without activity.")
    assert audit_count("session_locked") == 1


@pytest.mark.usefixtures("accounts")
async def test_sign_out(user: User) -> None:
    await sign_in(user, EMAIL[Role.ADMINISTRATOR])
    await user.should_see("Administration")
    await user.open("/logout")
    await user.should_see("Use your clinic account.")
    assert audit_count("sign_out") == 1
