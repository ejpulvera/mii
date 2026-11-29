"""Steps for worklist.feature, result.feature and review.feature (services the W2, W5 and W6 screens call)."""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable
from typing import Any

import pytest
from pytest_bdd import given, parsers, scenarios, then, when
from sqlmodel import func, select

from mii.db.models import AuditLog
from mii.db.session import session_scope
from mii.domain.access import Role
from mii.domain.worklist import filter_rows
from mii.services import analysis, review, worklist
from mii.services.auth import create_user
from mii.services.cases import get_case

pytestmark = pytest.mark.usefixtures("db")
scenarios("worklist.feature", "result.feature", "review.feature")


@pytest.fixture
def ctx(analysed: Callable[..., str]) -> dict[str, Any]:
    with session_scope() as s:
        rad = create_user(
            s,
            email="r@clinic.example",
            full_name="R. Santos",
            role=Role.RADIOLOGIST,
            password="a long radiologist password",
        )
    return {"make": analysed, "rad": rad.user_id, "ids": {}, "filters": {}}


def _p(value: str) -> float | None:
    return float(value) if value.strip() else None


@given("analysed cases:")
def seeded(ctx: dict[str, Any], datatable: list[list[str]]) -> None:
    for code, right, left in datatable[1:]:
        ctx["ids"][code] = ctx["make"](code, right=_p(right), left=_p(left))


@given(parsers.parse("an analysed case {code} with right {right:f} and left {left:f}"))
def one_case(ctx: dict[str, Any], code: str, right: float, left: float) -> None:
    ctx["ids"][code] = ctx["make"](code, right=right, left=left)
    ctx["case"] = code


@given(parsers.parse("an analysed High case {code}"))
def high_case(ctx: dict[str, Any], code: str) -> None:
    ctx["ids"][code] = ctx["make"](code, right=0.91)
    ctx["case"] = code


@given(parsers.parse("another case {code} is analysed as High"))
def another_high(ctx: dict[str, Any], code: str) -> None:
    ctx["ids"][code] = ctx["make"](code, right=0.88)


def _listed(ctx: dict[str, Any]) -> list[Any]:
    with session_scope() as s:
        rows = worklist.rows(s)
    start = time.perf_counter()
    shown = filter_rows(rows, **ctx["filters"])
    ctx["elapsed"] = time.perf_counter() - start
    return shown


@when("the radiologist opens the worklist")
def open_worklist(ctx: dict[str, Any]) -> None:
    ctx["filters"] = {}
    ctx["shown"] = _listed(ctx)


@when(parsers.parse('the radiologist filters by tier "{tier}"'))
def filter_tier(ctx: dict[str, Any], tier: str) -> None:
    ctx["filters"] = {"tier": tier}
    ctx["shown"] = _listed(ctx)


@when(parsers.parse('the radiologist filters by status "{status}"'))
def filter_status(ctx: dict[str, Any], status: str) -> None:
    ctx["filters"] = {"status": status}
    ctx["shown"] = _listed(ctx)


def _codes(ctx: dict[str, Any]) -> list[str]:
    return [r.patient_code for r in ctx["shown"]]


@then(parsers.parse("the cases appear in the order {codes}"))
def in_order(ctx: dict[str, Any], codes: str) -> None:
    assert _codes(ctx) == codes.split(", ")


@then(parsers.parse("the tiers are {tiers}"))
def tiers(ctx: dict[str, Any], tiers: str) -> None:
    assert [r.tier.value for r in ctx["shown"]] == tiers.split(", ")


@then(parsers.parse("the probabilities are {ps}"))
def probabilities(ctx: dict[str, Any], ps: str) -> None:
    assert [f"{r.probability:.2f}" for r in ctx["shown"]] == ps.split(", ")


@then(parsers.parse("only {codes} are listed"))
@then(parsers.parse("only {codes} is listed"))
def only(ctx: dict[str, Any], codes: str) -> None:
    assert _codes(ctx) == codes.split(", ")


@then(parsers.parse("{code} is not listed"))
def not_listed(ctx: dict[str, Any], code: str) -> None:
    assert code not in _codes(ctx)


@then("the filter took under 2 seconds")
def fast(ctx: dict[str, Any]) -> None:
    assert ctx["elapsed"] < 2


@then(parsers.parse("the High badge shows {n:d}"))
def badge(ctx: dict[str, Any], n: int) -> None:
    with session_scope() as s:
        assert worklist.unread_high(s) == n


def _case(ctx: dict[str, Any], code: str | None = None) -> Any:
    return get_case_by_code(ctx, code or ctx["case"])


def get_case_by_code(ctx: dict[str, Any], code: str) -> Any:
    with session_scope() as s:
        return get_case(s, ctx["ids"][code])


@given(parsers.parse("the radiologist accepted {code}"))
def accepted(ctx: dict[str, Any], code: str) -> None:
    with session_scope() as s:
        case = get_case(s, ctx["ids"][code])
        review.accept(s, case, by=ctx["rad"], birads="4B")


@given("the radiologist accepts it")
@when("the radiologist accepts it")
@when("the radiologist accepts it again")
def accept_it(ctx: dict[str, Any]) -> None:
    _accept(ctx, "4B")


@when(parsers.re(r'the radiologist accepts it with BI-RADS "(?P<birads>[^"]*)"'))
def accept_with(ctx: dict[str, Any], birads: str) -> None:
    _accept(ctx, birads)


def _accept(ctx: dict[str, Any], birads: str) -> None:
    try:
        with session_scope() as s:
            review.accept(s, get_case(s, ctx["ids"][ctx["case"]]), by=ctx["rad"], birads=birads or None)
        ctx["error"] = None
    except review.ReviewError as exc:
        ctx["error"] = str(exc)


def _override(ctx: dict[str, Any], tier: str, birads: str, reason: str, confirmed: bool) -> None:
    try:
        with session_scope() as s:
            review.override(
                s,
                get_case(s, ctx["ids"][ctx["case"]]),
                by=ctx["rad"],
                reader_tier=tier or None,
                birads=birads or None,
                reason=reason,
                confirmed=confirmed,
            )
        ctx["error"] = None
    except review.ReviewError as exc:
        ctx["error"] = str(exc)


@when(
    parsers.re(
        r'the radiologist overrides it with tier "(?P<tier>[^"]*)", BI-RADS "(?P<birads>[^"]*)" '
        r'and reason "(?P<reason>[^"]*)"'
    )
)
def override_it(ctx: dict[str, Any], tier: str, birads: str, reason: str) -> None:
    _override(ctx, tier, birads, reason, confirmed=False)


@when(
    parsers.re(
        r'the radiologist confirms lowering it with tier "(?P<tier>[^"]*)", BI-RADS "(?P<birads>[^"]*)" '
        r'and reason "(?P<reason>[^"]*)"'
    )
)
def confirm_override(ctx: dict[str, Any], tier: str, birads: str, reason: str) -> None:
    _override(ctx, tier, birads, reason, confirmed=True)


@then(parsers.parse('the override is refused with "{problem}"'))
@then(parsers.parse('the review is refused with "{problem}"'))
def refused(ctx: dict[str, Any], problem: str) -> None:
    assert ctx["error"] and problem in ctx["error"], ctx["error"]


@then("no review is stored")
def no_review(ctx: dict[str, Any]) -> None:
    with session_scope() as s:
        assert review.get_review(s, uuid.UUID(ctx["ids"][ctx["case"]])) is None


@then(parsers.parse('a review "{decision}" with reader tier "{tier}" is stored with the reviewer and time'))
def stored(ctx: dict[str, Any], decision: str, tier: str) -> None:
    with session_scope() as s:
        rv = review.get_review(s, uuid.UUID(ctx["ids"][ctx["case"]]))
        assert rv is not None and (rv.decision, rv.reader_tier, rv.reviewer_id) == (decision, tier, ctx["rad"])
        assert rv.created_at is not None and rv.model_tier == "High" and rv.model_version_id == "mii-cbis-3.0"


@then(parsers.parse('the review records BI-RADS "{birads}"'))
def stored_birads(ctx: dict[str, Any], birads: str) -> None:
    with session_scope() as s:
        rv = review.get_review(s, uuid.UUID(ctx["ids"][ctx["case"]]))
        assert rv is not None and rv.birads == birads


@then(parsers.parse('the case status is "{status}"'))
def status(ctx: dict[str, Any], status: str) -> None:
    assert _case(ctx).status == status


@then("the audit log records the review")
def audited(ctx: dict[str, Any]) -> None:
    with session_scope() as s:
        assert s.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.action == "review")) == 1


@then(
    parsers.re(
        r'the right breast result is probability (?P<p>[\d.]+), tier "(?P<tier>\w+)", (?P<views>\d) views, '
        r'(?P<feats>\d+) features, model "(?P<model>[^"]+)"'
    )
)
def result_fields(ctx: dict[str, Any], p: str, tier: str, views: str, feats: str, model: str) -> None:
    with session_scope() as s:
        r = next(r for r in analysis.results(s, uuid.UUID(ctx["ids"][ctx["case"]])) if r.laterality == "R")
    assert (r.probability_cal, r.tier, r.n_views, r.n_features, r.model_version_id) == (
        float(p),
        tier,
        int(views),
        int(feats),
        model,
    )
    ctx["result"] = r


@then(parsers.parse("the CNN shares are {shares}"))
def shares(ctx: dict[str, Any], shares: str) -> None:
    got = ctx["result"].contributions_json["share"]
    for part in shares.split(", "):
        name, value = part.split(" ")
        assert round(got[name], 2) == float(value)


@then(parsers.parse('the case tier is "{tier}" and the worklist probability is {p:f}'))
def case_tier(ctx: dict[str, Any], tier: str, p: float) -> None:
    with session_scope() as s:
        row = next(r for r in worklist.rows(s) if r.case_id == ctx["ids"][ctx["case"]])
    assert (row.tier.value, row.probability) == (tier, p)
