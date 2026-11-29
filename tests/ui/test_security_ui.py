"""TC-29 (ASVS L1): session ID rotated at sign-in and sign-out, cookie flags, security headers."""

from __future__ import annotations

import pytest
from nicegui import ui
from nicegui.testing import User
from sqlalchemy import Engine

from mii.db.session import session_scope
from mii.domain.access import Role
from mii.services.auth import create_user
from mii.web import security

PASSWORD = "correct horse battery"


@pytest.fixture
def radiologist(db: Engine) -> None:
    with session_scope() as s:
        create_user(s, email="r@clinic.example", full_name="R. Santos", role=Role.RADIOLOGIST, password=PASSWORD)


def cookie(user: User) -> str | None:
    return user.http_client.cookies.get(security.SESSION_COOKIE)


async def sign_in(user: User) -> None:
    await user.open("/login")
    user.find("E-mail").type("r@clinic.example")
    user.find("Password").type(PASSWORD)
    user.find(kind=ui.button, content="Sign in").click()
    await user.should_see("Triage worklist")


@pytest.mark.usefixtures("radiologist")
async def test_sign_in_gives_the_browser_a_new_session(user: User) -> None:
    await user.open("/login")
    before = cookie(user)
    assert before
    user.find("E-mail").type("r@clinic.example")
    user.find("Password").type(PASSWORD)
    user.find(kind=ui.button, content="Sign in").click()
    await user.should_see("Triage worklist")
    after = cookie(user)
    assert after and after != before
    assert (await user.http_client.get("/api/v1/me")).status_code == 200


@pytest.mark.usefixtures("radiologist")
async def test_the_old_session_cookie_is_not_signed_in(user: User) -> None:
    await user.open("/login")
    old = cookie(user)
    await sign_in(user)
    user.http_client.cookies.clear()
    user.http_client.cookies.set(security.SESSION_COOKIE, str(old))
    assert (await user.http_client.get("/api/v1/me")).status_code == 401


@pytest.mark.usefixtures("radiologist")
async def test_sign_out_rotates_and_ends_the_session(user: User) -> None:
    await sign_in(user)
    signed_in = cookie(user)
    response = await user.http_client.get("/logout", follow_redirects=False)
    assert response.status_code in (302, 307)
    assert cookie(user) != signed_in
    user.http_client.cookies.clear()
    user.http_client.cookies.set(security.SESSION_COOKIE, str(signed_in))
    assert (await user.http_client.get("/api/v1/me")).status_code == 401


async def test_a_forged_or_reused_ticket_does_not_sign_in(user: User, db: Engine) -> None:
    await user.open("/login")
    response = await user.http_client.get("/auth/complete?t=not-a-ticket", follow_redirects=False)
    assert response.headers["location"] == "/login"
    assert (await user.http_client.get("/api/v1/me")).status_code == 401


async def test_every_response_has_the_security_headers(user: User, db: Engine) -> None:
    await user.open("/login")
    for path in ("/login", "/healthz", "/static/fonts/atkinson-hyperlegible-latin-400-normal.woff2"):
        h = (await user.http_client.get(path)).headers
        assert h["x-frame-options"] == "DENY", path
        assert h["x-content-type-options"] == "nosniff", path
        assert "frame-ancestors 'none'" in h["content-security-policy"], path
        assert h["referrer-policy"] == "no-referrer", path


async def test_session_cookie_is_http_only_and_same_site(user: User, db: Engine) -> None:
    response = await user.http_client.get("/login")
    set_cookie = response.headers.get("set-cookie", "").lower()
    assert security.SESSION_COOKIE in set_cookie
    assert "httponly" in set_cookie
    assert "samesite=lax" in set_cookie
