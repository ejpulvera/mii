"""Case service paths the Gherkin scenarios don't cover: removal, locking after analysis starts, listing."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date

import pytest
from sqlalchemy import Engine

from mii.db.session import session_scope
from mii.domain.access import Role
from mii.domain.cases import Status
from mii.domain.images import IntakeError, Laterality, View
from mii.services.auth import create_user
from mii.services.cases import (
    CaseError,
    add_image,
    case_images,
    get_case,
    recent_cases,
    register_case,
    remove_image,
)
from mii.services.storage import ImageStore

R, CC = Laterality.RIGHT, View.CC


@pytest.fixture
def case_id(db: Engine) -> str:
    with session_scope() as s:
        user = create_user(
            s, email="t@clinic.example", full_name="T", role=Role.TECHNOLOGIST, password="a long technologist password"
        )
        case = register_case(
            s,
            patient_code="PT-2026-0001",
            birth_year=1970,
            exam_date=date(2026, 11, 1),
            facility="Site",
            density="C",
            by=user.user_id,
        )
        return str(case.case_id)


def test_remove_image_returns_case_to_draft(case_id: str, store: ImageStore, make_image: Callable[..., bytes]) -> None:
    with session_scope() as s:
        case = get_case(s, case_id)
        assert case is not None
        add_image(s, store, case, make_image(), R, CC, by=case.created_by)
        assert case.status == Status.READY
        remove_image(s, store, case, R, CC, by=case.created_by)
        remove_image(s, store, case, R, CC, by=case.created_by)  # removing an empty slot is harmless
        assert case.status == Status.DRAFT and case_images(s, case.case_id) == []


def test_replacing_a_slot_keeps_one_image(case_id: str, store: ImageStore, make_image: Callable[..., bytes]) -> None:
    with session_scope() as s:
        case = get_case(s, case_id)
        assert case is not None
        add_image(s, store, case, make_image(), R, CC, by=case.created_by)
        add_image(s, store, case, make_image(1000, 1200), R, CC, by=case.created_by)
        images = case_images(s, case.case_id)
        assert len(images) == 1 and images[0].width == 1000


def test_images_are_locked_once_analysis_starts(
    case_id: str, store: ImageStore, make_image: Callable[..., bytes]
) -> None:
    with session_scope() as s:
        case = get_case(s, case_id)
        assert case is not None
        case.status = Status.QUEUED.value
        with pytest.raises(IntakeError, match="already being analysed"):
            add_image(s, store, case, make_image(), R, CC, by=case.created_by)
        with pytest.raises(IntakeError, match="already being analysed"):
            remove_image(s, store, case, R, CC, by=case.created_by)


def test_recent_cases_and_bad_ids(case_id: str) -> None:
    with session_scope() as s:
        case = get_case(s, case_id)
        assert case is not None
        assert [c.case_id for c in recent_cases(s, case.created_by)] == [case.case_id]
        assert get_case(s, "not-a-uuid") is None


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [({"density": "E"}, "density"), ({"exam_date": date(1985, 1, 1)}, "before 1990"), ({"facility": ""}, "clinic")],
)
def test_register_rejects(case_id: str, kwargs: dict[str, object], message: str) -> None:
    args: dict[str, object] = {
        "patient_code": "PT-2026-0002",
        "birth_year": 1970,
        "exam_date": date(2026, 11, 1),
        "facility": "Site",
        "density": None,
    }
    args.update(kwargs)
    with session_scope() as s:
        case = get_case(s, case_id)
        assert case is not None
        with pytest.raises(CaseError, match=message):
            register_case(s, by=case.created_by, **args)  # type: ignore[arg-type]
