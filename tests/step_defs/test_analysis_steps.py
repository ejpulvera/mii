"""Steps for analysis.feature: the real job queue (Procrastinate, in memory) against a fake inference service."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Callable
from datetime import date
from typing import Any

import pytest
from procrastinate.testing import InMemoryConnector
from pytest_bdd import given, parsers, scenarios, then, when

from mii import jobs
from mii.db.session import session_scope
from mii.domain.access import Role
from mii.domain.images import Laterality, View
from mii.services import analysis, models_registry
from mii.services.auth import create_user
from mii.services.cases import add_image, get_case, register_case
from mii.services.storage import ImageStore

pytestmark = pytest.mark.usefixtures("db")
scenarios("analysis.feature")


@pytest.fixture
def ctx(fake_inference: Any, store: ImageStore) -> dict[str, Any]:
    with session_scope() as s:
        tech = create_user(
            s, email="t@clinic.example", full_name="T", role=Role.TECHNOLOGIST, password="a long technologist password"
        )
        dev = create_user(
            s, email="d@clinic.example", full_name="D", role=Role.MODEL_DEVELOPER, password="a long developer password"
        )
        return {"fake": fake_inference, "store": store, "tech": tech.user_id, "dev": dev.user_id}


def _validate(ctx: dict[str, Any]) -> Any:
    client = jobs.inference()
    with session_scope() as s:
        return models_registry.record_validation(s, client.model(), client.validate(), by=ctx["dev"])


@given(parsers.parse('a validated active model "{version}"'))
def validated(ctx: dict[str, Any], version: str) -> None:
    ctx["fake"].version = version
    assert _validate(ctx) is not None


@given(parsers.parse('a ready case with "{slots}" uploaded'))
def ready_case(ctx: dict[str, Any], make_image: Callable[..., bytes], slots: str) -> None:
    with session_scope() as s:
        case = register_case(
            s,
            patient_code="PT-2026-0004",
            birth_year=1970,
            exam_date=date(2026, 11, 20),
            facility="Site",
            density=None,
            by=ctx["tech"],
        )
        for slot in slots.split(", "):
            lat, view = slot.split("-")
            add_image(s, ctx["store"], case, make_image(), Laterality(lat), View(view), by=ctx["tech"])
        ctx["case_id"] = str(case.case_id)
        assert case.status == "ready"


@given(parsers.parse("the inference service fails {n:d} times"))
def fails(ctx: dict[str, Any], n: int) -> None:
    ctx["fake"].fail_next = n


@given(parsers.parse('the inference service now runs "{version}"'))
def new_version(ctx: dict[str, Any], version: str) -> None:
    ctx["fake"].version, ctx["fake"].sha = version, "b" * 64


@given("its golden set does not reproduce")
def golden_fails(ctx: dict[str, Any]) -> None:
    ctx["fake"].validate_passes = False


@given("a model developer validated the service's bundle")
@when("a model developer validates the service's bundle")
def developer_validates(ctx: dict[str, Any]) -> None:
    ctx["validated"] = _validate(ctx)


@when(parsers.parse('the service is rolled back to "{version}" and it is re-activated'))
def rollback(ctx: dict[str, Any], version: str) -> None:
    ctx["fake"].version, ctx["fake"].sha = version, "a" * 64
    with session_scope() as s:
        models_registry.activate(s, version, by=ctx["dev"])


async def _run_queue(ctx: dict[str, Any]) -> None:
    with jobs.app.replace_connector(InMemoryConnector()):
        await _drain(ctx)


async def _drain(ctx: dict[str, Any]) -> None:
    async with jobs.app.open_async():
        await jobs.analyse_case.defer_async(case_id=ctx["case_id"])
        with session_scope() as s:
            case = get_case(s, ctx["case_id"])
            ctx["status_before_worker"] = case.status if case else None
        for _ in range(6):  # each pass runs the jobs that are due; retries are scheduled 15 s later
            for job in jobs.app.connector.jobs.values():
                job["scheduled_at"] = None
            await jobs.app.run_worker_async(queues=["analysis"], wait=False, install_signal_handlers=False)


@when("the technologist runs the analysis")
@then("the technologist can run the analysis to completion")
def run_analysis(ctx: dict[str, Any]) -> None:
    with session_scope() as s:
        case = get_case(s, ctx["case_id"])
        assert case is not None
        analysis.submit(s, case, by=ctx["tech"])
    ctx["fake"].calls.clear()
    asyncio.run(_run_queue(ctx))
    if ctx.get("validated") is not None and ctx["fake"].version == "mii-cbis-3.0":
        with session_scope() as s:
            case = get_case(s, ctx["case_id"])
            assert case is not None and case.status == "completed"


@then(parsers.parse('the case status was "{status}" before the worker ran'))
def status_before(ctx: dict[str, Any], status: str) -> None:
    assert ctx["status_before_worker"] == status


@then(parsers.parse('the case status is "{status}"'))
def status_now(ctx: dict[str, Any], status: str) -> None:
    with session_scope() as s:
        case = get_case(s, ctx["case_id"])
        assert case is not None and case.status == status, (case.status if case else None, case and case.analysis_error)


@then(parsers.parse('the {side} breast has probability {p:f}, tier "{tier}" and {n:d} view'))
@then(parsers.parse('the {side} breast has probability {p:f}, tier "{tier}" and {n:d} views'))
def breast_result(ctx: dict[str, Any], side: str, p: float, tier: str, n: int) -> None:
    lat = "R" if side == "right" else "L"
    with session_scope() as s:
        r = next(r for r in analysis.results(s, uuid.UUID(ctx["case_id"])) if r.laterality == lat)
        assert (r.probability_cal, r.tier, r.n_views, r.model_version_id) == (p, tier, n, "mii-cbis-3.0")
        assert abs(sum(r.contributions_json["share"].values()) - 1) < 1e-9


@then(parsers.parse('the case tier is "{tier}"'))
def tier(ctx: dict[str, Any], tier: str) -> None:
    with session_scope() as s:
        case = get_case(s, ctx["case_id"])
        assert case is not None and case.priority_tier == tier


@then("every analysed image has a stored heat-map overlay")
def heatmaps(ctx: dict[str, Any]) -> None:
    with session_scope() as s:
        results = analysis.results(s, uuid.UUID(ctx["case_id"]))
    stored = [h for r in results for h in r.heatmaps_json]
    assert len(stored) == 3
    for h in stored:
        assert ctx["store"].get(h["blob_uri"]).startswith(b"\x89PNG")  # decrypts to a PNG
        assert ctx["store"].backend.get(h["blob_uri"])[:4] != b"\x89PNG"  # encrypted at rest


@then("the uncalibrated probability is stored for audit")
def raw_stored(ctx: dict[str, Any]) -> None:
    with session_scope() as s:
        assert all(r.probability_raw > 0 for r in analysis.results(s, uuid.UUID(ctx["case_id"])))


@then(parsers.parse("the inference service was called {n:d} time"))
@then(parsers.parse("the inference service was called {n:d} times"))
def called(ctx: dict[str, Any], n: int) -> None:
    assert ctx["fake"].calls.count("/v1/model") == n
    with session_scope() as s:
        case = get_case(s, ctx["case_id"])
        assert case is not None and case.analysis_attempts == n


@then(parsers.parse('the case shows the reason "{text}"'))
def reason(ctx: dict[str, Any], text: str) -> None:
    with session_scope() as s:
        case = get_case(s, ctx["case_id"])
        assert case is not None and text in case.analysis_error, case.analysis_error if case else None


@then("no breast results are stored")
def no_results(ctx: dict[str, Any]) -> None:
    with session_scope() as s:
        assert analysis.results(s, uuid.UUID(ctx["case_id"])) == []


@then("the bundle is rejected")
def rejected(ctx: dict[str, Any]) -> None:
    assert ctx["validated"] is None


@then(parsers.parse('"{version}" is still the active version'))
@then(parsers.parse('"{version}" is the active version'))
def active(ctx: dict[str, Any], version: str) -> None:
    with session_scope() as s:
        mv = models_registry.active(s)
        assert mv is not None and mv.model_version_id == version
