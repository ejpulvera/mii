"""TC-27 (NFR-02), web part: the worklist answers within 2 s with 500 open cases.

The cases come from `mii.cli seed-demo` (synthetic results scored with the active model's thresholds).
Concurrency (20 users) is measured with Locust: tests/load/locustfile.py.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable

import pytest
from nicegui import ui
from nicegui.testing import User
from sqlalchemy import Engine

from mii.cli import main as cli
from mii.db.session import session_scope
from mii.domain.access import Role
from mii.domain.worklist import order
from mii.services import demo, worklist
from mii.services.auth import create_user, find_user

PASSWORD = "correct horse battery"


async def test_worklist_with_500_open_cases_answers_within_2_seconds(
    user: User, analysed: Callable[..., str], capsys: pytest.CaptureFixture[str]
) -> None:
    analysed("PT-2026-0001", right=0.93)  # activates the model and creates the technologist
    assert cli(["seed-demo", "--cases", "499", "--by", "tech@clinic.example"]) == 0
    assert "Added 499 synthetic cases" in capsys.readouterr().out

    start = time.perf_counter()
    with session_scope() as s:
        rows = order(worklist.rows(s))
    service_s = time.perf_counter() - start
    assert len(rows) == 500
    assert service_s < 2, f"worklist query took {service_s:.2f} s"

    with session_scope() as s:
        create_user(s, email="r@clinic.example", full_name="R. Santos", role=Role.RADIOLOGIST, password=PASSWORD)
    await user.open("/login")
    user.find("E-mail").type("r@clinic.example")
    user.find("Password").type(PASSWORD)
    user.find(kind=ui.button, content="Sign in").click()
    await user.should_see("Triage worklist")
    start = time.perf_counter()
    await user.open("/worklist")
    await user.should_see(rows[0].case_code)
    page_s = time.perf_counter() - start
    assert page_s < 2, f"worklist page took {page_s:.2f} s"
    await user.should_see("Showing 1–50 of 500")  # drawn 50 at a time, worst first; none are hidden
    user.find("Next 50").click()
    await user.should_see("Showing 51–100 of 500")
    await user.should_see(rows[50].case_code)


def test_seeding_needs_an_active_model(db: Engine) -> None:
    with session_scope() as s, pytest.raises(demo.DemoError, match="Activate"):
        demo.seed(s, 5, created_by=uuid.uuid4(), environment="local")


def test_seeding_is_refused_in_production_and_skips_used_codes(analysed: Callable[..., str]) -> None:
    with session_scope() as s:
        found = find_user(s, "tech@clinic.example")
        assert found is not None
        tech = found.user_id
    with session_scope() as s:
        with pytest.raises(demo.DemoError, match="production"):
            demo.seed(s, 5, created_by=tech, environment="production")
        assert demo.seed(s, 5, created_by=tech, environment="local") == 5
    with session_scope() as s:
        assert demo.seed(s, 7, created_by=tech, environment="local") == 2  # codes already used are skipped
