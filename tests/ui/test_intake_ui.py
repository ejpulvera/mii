"""W3 in NiceGUI's simulated browser: a technologist registers a case and uploads views."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from nicegui import ui
from nicegui.testing import User
from sqlalchemy import Engine
from sqlmodel import select

from mii.db.models import CaseImage, ExamCase
from mii.db.session import session_scope
from mii.domain.access import Role
from mii.services.auth import create_user
from mii.services.storage import ImageStore

PASSWORD = "correct horse battery"


@pytest.fixture
def technologist(db: Engine) -> None:
    with session_scope() as s:
        create_user(s, email="t@clinic.example", full_name="T. Cruz", role=Role.TECHNOLOGIST, password=PASSWORD)


async def sign_in(user: User) -> None:
    await user.open("/login")
    user.find("E-mail").type("t@clinic.example")
    user.find("Password").type(PASSWORD)
    user.find(kind=ui.button, content="Sign in").click()
    await user.should_see("Case details")  # technologists land on New case


@pytest.mark.usefixtures("technologist")
async def test_identifier_in_code_is_refused(user: User) -> None:
    await sign_in(user)
    user.find("Patient code").type("Maria Santos")
    user.find("Birth year").type("1970")
    user.find("Referring clinic or screening site").type("Cebu screening site 2")
    user.find(kind=ui.button, content="Create case and add images").click()
    await user.should_see("This looks like a name. Use the pseudonymised code instead.")
    with session_scope() as s:
        assert s.exec(select(ExamCase)).first() is None


@pytest.mark.usefixtures("technologist")
async def test_register_and_upload(user: User, store: ImageStore, make_image: Callable[..., bytes]) -> None:
    await sign_in(user)
    user.find("Patient code").type("PT-2026-0187")
    user.find("Birth year").type("1970")
    user.find("Referring clinic or screening site").type("Cebu screening site 2")
    user.find(kind=ui.button, content="Create case and add images").click()
    await user.should_see("Right breast: no images")
    await user.should_see("Draft: images missing or need fixing")

    upload = user.find(kind=ui.upload, marker="upload-R-CC").elements.pop()
    await upload.handle_uploads([ui.upload.SmallFileUpload("scan.png", "image/png", make_image(896, 1152))])
    await user.should_see("Ready for analysis")
    await user.should_see("Right breast: one view")
    with session_scope() as s:
        image = s.exec(select(CaseImage)).one()
        assert (image.laterality, image.view, image.check_passed) == ("R", "CC", True)
