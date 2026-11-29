"""pytest-bdd steps for triage.feature. In the full app the worklist steps drive the NiceGUI `User` fixture;
here they call the same domain functions the page uses."""

from pytest_bdd import given, parsers, scenarios, then, when

from mii.domain.triage import TIER_SHAPE, Thresholds, Tier, assign_tier, worklist_key

scenarios("triage.feature")


@given(parsers.parse("the active model has thresholds t_low {t_low:f} and t_high {t_high:f}"), target_fixture="th")
def active_thresholds(t_low: float, t_high: float) -> Thresholds:
    return Thresholds(t_low, t_high)


@given(parsers.parse("an analysed case with probability {p:f}"), target_fixture="case_p")
def analysed_case(p: float) -> float:
    return p


@then(parsers.parse("its tier is {tier}"))
def check_tier(case_p: float, th: Thresholds, tier: str) -> None:
    assert assign_tier(case_p, th) == Tier(tier)


@then(parsers.parse("the tier is shown with a {shape} icon"))
def check_shape(case_p: float, th: Thresholds, shape: str) -> None:
    assert TIER_SHAPE[assign_tier(case_p, th)] == shape


@given(parsers.parse("analysed cases with probabilities {a:f}, {b:f} and {c:f}"), target_fixture="probs")
def analysed_cases(a: float, b: float, c: float) -> list[float]:
    return [a, b, c]


@when("the radiologist opens the triage worklist", target_fixture="worklist")
def open_worklist(probs: list[float], th: Thresholds) -> list[tuple[Tier, float]]:
    rows = [(assign_tier(p, th), p) for p in probs]
    return sorted(rows, key=lambda r: worklist_key(*r))


@then(parsers.parse("the tiers appear in the order {order}"))
def check_order(worklist: list[tuple[Tier, float]], order: str) -> None:
    expected = [t.strip() for t in order.replace(" and ", ", ").split(",")]
    assert [t.value for t, _ in worklist] == expected


@then(parsers.parse("all {n:d} cases are visible"))
def check_visible(worklist: list[tuple[Tier, float]], n: int) -> None:
    assert len(worklist) == n
