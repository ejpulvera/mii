"""Run analysis (W3/W4) and model validation (FR-24) in NiceGUI's simulated browser, with a fake inference service."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import date
from typing import Any

import pytest
from nicegui import ui
from nicegui.testing import User
from sqlalchemy import Engine

from mii import jobs
from mii.db.session import session_scope
from mii.domain.access import Role
from mii.domain.images import Laterality, View
from mii.services import models_registry
from mii.services.auth import create_user
from mii.services.cases import add_image, get_case, register_case
from mii.services.storage import ImageStore

PASSWORD = "correct horse battery"


@pytest.fixture
def setup(db: Engine, fake_inference: Any, store: ImageStore, make_image: Callable[..., bytes]) -> dict[str, Any]:
    with session_scope() as s:
        tech = create_user(s, email="t@clinic.example", full_name="T", role=Role.TECHNOLOGIST, password=PASSWORD)
        create_user(s, email="d@clinic.example", full_name="D", role=Role.MODEL_DEVELOPER, password=PASSWORD)
        case = register_case(
            s,
            patient_code="PT-2026-0005",
            birth_year=1970,
            exam_date=date(2026, 11, 20),
            facility="Site",
            density=None,
            by=tech.user_id,
        )
        for view in View:
            add_image(s, store, case, make_image(), Laterality.RIGHT, view, by=tech.user_id)
        return {"case_id": str(case.case_id), "fake": fake_inference, "tech": tech.user_id}


async def sign_in(user: User, email: str, landing: str) -> None:
    await user.open("/login")
    user.find("E-mail").type(email)
    user.find("Password").type(PASSWORD)
    user.find(kind=ui.button, content="Sign in").click()
    await user.should_see(landing)


async def test_developer_validates_then_technologist_runs_analysis(user: User, setup: dict[str, Any]) -> None:
    await sign_in(user, "d@clinic.example", "Inference service")
    await user.should_see("This bundle is not the active validated version")
    user.find(kind=ui.button, content="Validate and activate this bundle").click()
    await user.should_see("mii-cbis-3.0 passed", retries=50)
    with session_scope() as s:
        assert models_registry.active(s) is not None

    await user.open("/logout")
    await sign_in(user, "t@clinic.example", "Case details")
    await user.open(f"/cases/{setup['case_id']}/images")
    await user.should_see("Ready for analysis")
    user.find(kind=ui.button, content="Run analysis").click()
    for _ in range(100):  # the analysis runs in a background thread
        with session_scope() as s:
            case = get_case(s, setup["case_id"])
            if case is not None and case.status == "completed":
                break
        await asyncio.sleep(0.05)
    await user.should_see("Analysis completed with mii-cbis-3.0", retries=100)
    assert case is not None and case.priority_tier == "High"


async def test_analysis_without_a_validated_model_is_flagged(user: User, setup: dict[str, Any]) -> None:
    await sign_in(user, "t@clinic.example", "Case details")
    await user.open(f"/cases/{setup['case_id']}/images")
    user.find(kind=ui.button, content="Run analysis").click()
    await user.should_see("No model version is active", retries=100)
    await user.should_see("Try again")
    assert jobs._worker is None  # no PostgreSQL queue in this test: the inline runner was used
