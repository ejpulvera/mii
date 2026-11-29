"""Steps for case.feature and upload.feature, calling the same services as the W3 page."""

from __future__ import annotations

import io
import re
from collections.abc import Callable
from datetime import date
from typing import Any

import pytest
from pytest_bdd import given, parsers, scenarios, then, when

from mii.db.session import session_scope
from mii.domain.access import Role
from mii.domain.images import MAX_UPLOAD_BYTES, IntakeError, Laterality, View
from mii.services.auth import create_user
from mii.services.cases import CaseError, add_image, case_images, case_readiness, get_case, register_case
from mii.services.storage import ImageStore

pytestmark = pytest.mark.usefixtures("db")
scenarios("case.feature", "upload.feature")

TODAY = date(2026, 11, 29)


@pytest.fixture
def ctx() -> dict[str, Any]:
    return {}


def _slot(label: str) -> tuple[Laterality, View]:
    lat, view = label.split("-")
    return Laterality(lat), View(view)


@given("a technologist is signed in")
def technologist(ctx: dict[str, Any]) -> None:
    with session_scope() as s:
        user = create_user(
            s,
            email="t@clinic.example",
            full_name="T. Cruz",
            role=Role.TECHNOLOGIST,
            password="a long technologist password",
        )
        ctx["user_id"] = user.user_id


def _register(ctx: dict[str, Any], code: str, year: int, exam: str, site: str) -> None:
    try:
        with session_scope() as s:
            case = register_case(
                s,
                patient_code=code,
                birth_year=year,
                exam_date=date.fromisoformat(exam),
                facility=site,
                density=None,
                by=ctx["user_id"],
                today=TODAY,
            )
            ctx["case_id"], ctx["error"] = case.case_id, None
    except CaseError as exc:
        ctx["error"] = str(exc)


@given(parsers.parse('they registered "{code}" born {year:d}, exam "{exam}" at "{site}"'))
@when(parsers.parse('they register "{code}" born {year:d}, exam "{exam}" at "{site}"'))
def register(ctx: dict[str, Any], code: str, year: int, exam: str, site: str) -> None:
    _register(ctx, code, year, exam, site)


@given("a registered case")
def a_case(ctx: dict[str, Any]) -> None:
    _register(ctx, "PT-2026-0187", 1970, "2026-11-20", "Cebu screening site 2")


def _upload(ctx: dict[str, Any], store: ImageStore, data: bytes, slot: str) -> None:
    ctx["last_file"] = data
    lat, view = _slot(slot)
    try:
        with session_scope() as s:
            case = get_case(s, ctx["case_id"])
            assert case is not None
            add_image(s, store, case, data, lat, view, by=ctx["user_id"])
            ctx["error"] = None
    except IntakeError as exc:
        ctx["error"] = str(exc)


def _file(problem: str, make_image: Callable[..., bytes], make_dicom: Callable[..., bytes]) -> bytes:
    if m := re.fullmatch(r"a (PNG|JPEG|DICOM) image of (\d+) x (\d+) px", problem):
        kind, w, h = m.group(1), int(m.group(2)), int(m.group(3))
        return make_dicom(w, h) if kind == "DICOM" else make_image(w, h, kind)
    if problem == "a truncated PNG":
        return make_image()[:200]
    if m := re.fullmatch(r'a DICOM tagged "(\w)" "(\w+)"', problem):
        return make_dicom(laterality=m.group(1), view=m.group(2))
    if problem == "a DICOM with burned-in text":
        return make_dicom(burned_in=True)
    raise AssertionError(problem)


@when(parsers.parse('they upload {problem} as "{slot}"'))
def upload(
    ctx: dict[str, Any],
    store: ImageStore,
    make_image: Callable[..., bytes],
    make_dicom: Callable[..., bytes],
    problem: str,
    slot: str,
) -> None:
    if problem == "the same file":
        data = ctx["last_file"]
    elif problem == "a PDF":
        data = b"%PDF-1.7\n" + b"x" * 1000
    elif problem == "a PNG of 50 MB plus 1 byte":
        png = make_image()
        data = png + b"\0" * (MAX_UPLOAD_BYTES + 1 - len(png))
    else:
        data = _file(problem, make_image, make_dicom)
    _upload(ctx, store, data, slot)


@then(parsers.parse('a case is created with a code like "{pattern}"'))
def created(ctx: dict[str, Any], pattern: str) -> None:
    assert ctx["error"] is None
    with session_scope() as s:
        case = get_case(s, ctx["case_id"])
        assert case is not None and re.fullmatch(r"C-[A-Z2-9]{6}", case.case_code)


@then(parsers.parse('registration is refused with "{message}"'))
def refused(ctx: dict[str, Any], message: str) -> None:
    assert ctx["error"] and message in ctx["error"], ctx["error"]


@then(parsers.parse('the upload is refused with "{message}"'))
def upload_refused(ctx: dict[str, Any], message: str) -> None:
    assert ctx["error"] and message in ctx["error"], ctx["error"]
    with session_scope() as s:
        assert case_images(s, ctx["case_id"]) == []


@then(parsers.parse('the case status is "{status}"'))
def status(ctx: dict[str, Any], status: str) -> None:
    with session_scope() as s:
        case = get_case(s, ctx["case_id"])
        assert case is not None and case.status == status


def _image(ctx: dict[str, Any], slot: str) -> Any:
    lat, view = _slot(slot)
    with session_scope() as s:
        return next(i for i in case_images(s, ctx["case_id"]) if (i.laterality, i.view) == (lat.value, view.value))


@then(parsers.parse('the "{slot}" image passed the check'))
def passed(ctx: dict[str, Any], slot: str) -> None:
    image = _image(ctx, slot)
    assert image.check_passed, image.check_message


@then(parsers.parse('the "{slot}" image failed the check with "{message}"'))
def failed(ctx: dict[str, Any], slot: str, message: str) -> None:
    image = _image(ctx, slot)
    assert not image.check_passed and message in image.check_message, image.check_message


@then(parsers.parse('the right breast is flagged "{flag}"'))
def flagged(ctx: dict[str, Any], flag: str) -> None:
    with session_scope() as s:
        case = get_case(s, ctx["case_id"])
        assert case is not None
        assert case_readiness(s, case).breasts[Laterality.RIGHT] == flag


@then("the stored file is encrypted")
def encrypted(ctx: dict[str, Any], store: ImageStore) -> None:
    image = _image(ctx, "R-CC")
    raw = store.backend.get(image.blob_uri)
    assert raw[:4] not in (b"\x89PNG", b"\xff\xd8\xff\xe0") and b"DICM" not in raw[:200]
    assert len(store.get(image.blob_uri)) == image.size_bytes


@then("the stored DICOM has no patient name, ID, birth date, institution or private tags")
def deidentified(ctx: dict[str, Any], store: ImageStore) -> None:
    import pydicom

    ds = pydicom.dcmread(io.BytesIO(store.get(_image(ctx, "R-CC").blob_uri)))
    for tag in ("PatientName", "PatientID", "PatientBirthDate", "InstitutionName", "ReferringPhysicianName"):
        assert tag not in ds, tag
    assert not any(el.tag.is_private for el in ds)
    assert ds.PatientIdentityRemoved == "YES"
    assert ds.ImageLaterality == "R" and ds.Rows == 1152
