"""Steps for admin.feature and reports.feature."""

from __future__ import annotations

import csv
import io
import time
import uuid
from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Any

import pytest
from pypdf import PdfReader
from pytest_bdd import given, parsers, scenarios, then, when
from sqlmodel import select

from mii import jobs
from mii.db.models import AuditLog, ExamCase, Patient, Review
from mii.db.session import engine, session_scope
from mii.domain.access import Role
from mii.domain.thresholds import ThresholdError
from mii.services import analysis, export, history, models_registry, reports, review, thresholds, users_admin
from mii.services.auth import AccountError, authenticate, create_user, find_user, session_role
from mii.services.cases import get_case
from mii.services.storage import ImageStore

pytestmark = pytest.mark.usefixtures("db")
scenarios("admin.feature", "reports.feature")
PASSWORD = "a long enough password"


@pytest.fixture
def ctx(analysed: Callable[..., str], store: ImageStore, fake_inference: Any) -> dict[str, Any]:
    return {"make": analysed, "store": store, "fake": fake_inference, "ids": {}}


def uid(email: str) -> uuid.UUID:
    with session_scope() as s:
        u = find_user(s, email)
        assert u is not None
        return u.user_id


@given(parsers.parse('administrators "{a}" and "{b}"'))
def admins(ctx: dict[str, Any], a: str, b: str) -> None:
    with session_scope() as s:
        for e in (a, b):
            create_user(s, email=e, full_name=e.split("@")[0], role=Role.ADMINISTRATOR, password=PASSWORD)


@given(parsers.parse('a radiologist "{email}"'))
def radiologist(ctx: dict[str, Any], email: str) -> None:
    with session_scope() as s:
        create_user(s, email=email, full_name="R. Santos", role=Role.RADIOLOGIST, password=PASSWORD)


@given(parsers.parse("a validated active model with thresholds {low:f} and {high:f}"))
def active_model(ctx: dict[str, Any], low: float, high: float) -> None:
    ctx["make"]("PT-2026-0700", right=0.3)  # validates and activates the fake service's bundle
    with session_scope() as s:
        mv = models_registry.active(s)
        assert mv is not None and (mv.t_low, mv.t_high) == (low, high)


def _try(ctx: dict[str, Any], fn: Callable[[Any], Any]) -> None:
    try:
        with session_scope() as s:
            fn(s)
        ctx["error"] = None
    except (AccountError, ThresholdError, reports.ReportError) as exc:
        ctx["error"] = str(exc)


@when(parsers.parse('"{admin}" changes "{email}" to "{role}"'))
def change_role(ctx: dict[str, Any], admin: str, email: str, role: str) -> None:
    _try(ctx, lambda s: users_admin.set_role(s, uid(email), role, by=uid(admin)))


@given(parsers.parse('"{email}" is deactivated by "{admin}"'))
@when(parsers.parse('"{admin}" deactivates "{email}"'))
def deactivate(ctx: dict[str, Any], admin: str, email: str) -> None:
    _try(ctx, lambda s: users_admin.set_active(s, uid(email), False, by=uid(admin)))


@then(parsers.parse('the next request by "{email}" is treated as "{role}"'))
def next_role(ctx: dict[str, Any], email: str, role: str) -> None:
    with session_scope() as s:
        assert session_role(s, uid(email)) == role


@then(parsers.parse('the next request by "{email}" is signed out'))
def signed_out(ctx: dict[str, Any], email: str) -> None:
    with session_scope() as s:
        assert session_role(s, uid(email)) is None


@then(parsers.parse('"{email}" cannot sign in'))
def cannot_sign_in(ctx: dict[str, Any], email: str) -> None:
    with session_scope() as s:
        assert not authenticate(s, email, PASSWORD).ok


@then("the change is in the audit log")
def change_audited(ctx: dict[str, Any]) -> None:
    with session_scope() as s:
        assert any("role radiologist -> technologist" in a.detail for a in s.exec(select(AuditLog)))


@then(parsers.parse('the change is refused with "{text}"'))
@then(parsers.parse('the decision is refused with "{text}"'))
@then(parsers.parse('signing is refused with "{text}"'))
def refused(ctx: dict[str, Any], text: str) -> None:
    assert ctx["error"] and text in ctx["error"], ctx["error"]


@given(parsers.parse('"{a}" proposed thresholds {low:f} and {high:f} and "{b}" approved them'))
def proposed_and_approved(ctx: dict[str, Any], a: str, low: float, high: float, b: str) -> None:
    propose(ctx, a, low, high)
    approve(ctx, b)


@when(parsers.parse('"{admin}" proposes thresholds {low:f} and {high:f}'))
def propose(ctx: dict[str, Any], admin: str, low: float, high: float) -> None:
    with session_scope() as s:
        ctx["change"] = thresholds.propose(
            s, t_low=low, t_high=high, reason="Local calibration study.", by=uid(admin)
        ).change_id


@when(parsers.parse('"{admin}" tries to approve it'))
@when(parsers.parse('"{admin}" approves it'))
def approve(ctx: dict[str, Any], admin: str) -> None:
    _try(ctx, lambda s: thresholds.decide(s, ctx["change"], approve=True, by=uid(admin)))


@then(parsers.parse("the active thresholds are still {low:f} and {high:f}"))
@then(parsers.parse("the active thresholds are {low:f} and {high:f}"))
def active_thresholds(ctx: dict[str, Any], low: float, high: float) -> None:
    with session_scope() as s:
        mv = models_registry.active(s)
        assert mv is not None and (mv.t_low, mv.t_high) == (low, high)


@then("both administrators are in the audit log for the change")
def both_logged(ctx: dict[str, Any]) -> None:
    with session_scope() as s:
        who = {a.user_id for a in s.exec(select(AuditLog).where(AuditLog.entity == "thresholds"))}
    assert {uid("a1@clinic.example"), uid("a2@clinic.example")} <= who


@when(parsers.parse("a breast scoring {p:f} is analysed"))
def analyse_score(ctx: dict[str, Any], p: float) -> None:
    ctx["case_id"] = ctx["make"]("PT-2026-0701", right=p)


@then(parsers.parse('its tier is "{tier}"'))
def its_tier(ctx: dict[str, Any], tier: str) -> None:
    with session_scope() as s:
        case = get_case(s, ctx["case_id"])
        assert case is not None and case.priority_tier == tier


# ---------------------------------------------------------------- reports.feature
@given(parsers.re(r"an analysed case (?P<code>\S+) with right (?P<p>[\d.]+) accepted by \"(?P<email>[^\"]+)\""))
def accepted_case(ctx: dict[str, Any], code: str, p: str, email: str) -> None:
    ctx["code"] = code
    ctx["case_id"] = ctx["make"](code, right=float(p))
    with session_scope() as s:
        review.accept(s, get_case(s, ctx["case_id"]), by=uid(email), birads="4B")


@given(parsers.re(r"an analysed case (?P<code>\S+) with right (?P<p>[\d.]+) not yet reviewed"))
def unreviewed_case(ctx: dict[str, Any], code: str, p: str) -> None:
    ctx["case_id"] = ctx["make"](code, right=float(p))


@when(parsers.parse('"{email}" signs the report with impression "{text}"'))
def sign(ctx: dict[str, Any], email: str, text: str) -> None:
    start = time.perf_counter()

    def do(s: Any) -> None:
        ctx["report"] = reports.sign(s, ctx["store"], get_case(s, ctx["case_id"]), impression=text, by=uid(email))

    _try(ctx, do)
    ctx["elapsed"] = time.perf_counter() - start


@then("the PDF was made within 5 seconds")
def fast_pdf(ctx: dict[str, Any]) -> None:
    assert ctx["error"] is None and ctx["elapsed"] < 5


@then(parsers.parse("the PDF text contains {items}"))
def pdf_text(ctx: dict[str, Any], items: str) -> None:
    pdf = ctx["store"].get(ctx["report"].blob_uri)
    text = " ".join(page.extract_text() for page in PdfReader(io.BytesIO(pdf)).pages)
    for item in (i.strip().strip('"') for i in items.split('", "')):
        assert item in text, (item, text[:400])


@then("the stored PDF is encrypted")
def pdf_encrypted(ctx: dict[str, Any]) -> None:
    assert not ctx["store"].backend.get(ctx["report"].blob_uri).startswith(b"%PDF")


@given(parsers.parse("{n:d} finalised cases, every 10th one an override"))
def many_cases(ctx: dict[str, Any], n: int) -> None:
    rad = uid("r@clinic.example")
    now = datetime.now()
    patients, cases, reviews = [], [], []
    for i in range(n):
        pid, cid = uuid.uuid4(), uuid.uuid4()
        override = i % 10 == 0
        patients.append(
            {"patient_id": pid, "pseudonym_code": f"PT-2025-{i:04d}", "birth_year": 1970, "created_at": now}
        )
        cases.append(
            {
                "case_id": cid,
                "case_code": f"C-H{i:05d}",
                "patient_id": pid,
                "created_by": rad,
                "exam_date": date(2026, 11, 1),
                "facility": "Site",
                "density": None,
                "status": "reviewed",
                "priority_tier": "High",
                "analysis_attempts": 1,
                "analysis_error": "",
                "created_at": now,
                "updated_at": now,
            }
        )
        reviews.append(
            {
                "review_id": uuid.uuid4(),
                "case_id": cid,
                "reviewer_id": rad,
                "decision": "override" if override else "accept",
                "model_tier": "High",
                "reader_tier": "Intermediate" if override else "High",
                "birads": None,
                "override_reason": "",
                "model_version_id": "mii-cbis-3.0",
                "created_at": now - timedelta(minutes=i),
            }
        )
    with engine().begin() as conn:
        conn.execute(Patient.__table__.insert(), patients)  # type: ignore[attr-defined]
        conn.execute(ExamCase.__table__.insert(), cases)  # type: ignore[attr-defined]
        conn.execute(Review.__table__.insert(), reviews)  # type: ignore[attr-defined]


@when("the history is searched for overrides")
def search_overrides(ctx: dict[str, Any]) -> None:
    start = time.perf_counter()
    with session_scope() as s:
        ctx["rows"] = history.search(s, agreement="override")
        ctx["all"] = len(history.search(s, agreement="override", limit=100_000))
    ctx["elapsed"] = time.perf_counter() - start


@then(parsers.parse("{n:d} matches exist and the first {k:d} are returned within 2 seconds"))
def search_result(ctx: dict[str, Any], n: int, k: int) -> None:
    assert ctx["all"] == n and len(ctx["rows"]) == k and ctx["elapsed"] < 2
    assert all(not r.agreed for r in ctx["rows"])


@then("searching for one case code returns exactly that case")
def one_code(ctx: dict[str, Any]) -> None:
    with session_scope() as s:
        rows = history.search(s, text="c-h00123")
    assert [r.case_code for r in rows] == ["C-H00123"]


@when("the results are exported")
def do_export(ctx: dict[str, Any]) -> None:
    with session_scope() as s:
        ctx["csv"] = export.results_csv(s, b"test-key")
        ctx["csv2"] = export.results_csv(s, b"test-key")


@then("the CSV has a case hash and no patient code, case code or reviewer name")
def deidentified(ctx: dict[str, Any]) -> None:
    rows = list(csv.DictReader(io.StringIO(ctx["csv"])))
    assert rows and all(len(r["case_hash"]) == 16 for r in rows)
    text = ctx["csv"]
    with session_scope() as s:
        case = get_case(s, ctx["case_id"])
        assert case is not None
        assert case.case_code not in text and str(case.case_id) not in text
    assert "PT-2026" not in text and "R. Santos" not in text and "r@clinic.example" not in text


@then("the same case always gets the same hash")
def stable_hash(ctx: dict[str, Any]) -> None:
    assert ctx["csv"] == ctx["csv2"]
    assert export.case_hash("x", b"k1") != export.case_hash("x", b"k2")


@then(parsers.parse('the active model card names "{version}" and shows thresholds {low:f} and {high:f}'))
def model_card(ctx: dict[str, Any], version: str, low: float, high: float) -> None:
    with session_scope() as s:
        mv = models_registry.active(s)
        assert mv is not None
        card = mv.metrics_json["model_card"]
        assert (mv.model_version_id, card["version"], mv.t_low, mv.t_high) == (version, version, low, high)
    assert jobs.inference().model()["model_version"] == version
    _ = analysis
