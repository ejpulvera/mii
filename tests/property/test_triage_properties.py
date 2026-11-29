from hypothesis import given
from hypothesis import strategies as st

from mii.domain.triage import TIER_ORDER, Thresholds, assign_tier
from mii.domain.validators import ValidationError, validate_patient_code

prob = st.floats(min_value=0.0, max_value=1.0, allow_nan=False)


@st.composite
def thresholds(draw: st.DrawFn) -> Thresholds:
    a = draw(st.floats(min_value=0.0, max_value=0.98))
    b = draw(st.floats(min_value=a + 0.01, max_value=1.0))
    return Thresholds(a, b)


@given(prob, prob, thresholds())
def test_tier_is_monotonic_in_probability(p1: float, p2: float, th: Thresholds) -> None:
    lo, hi = sorted((p1, p2))
    assert TIER_ORDER[assign_tier(hi, th)] <= TIER_ORDER[assign_tier(lo, th)]


@given(st.from_regex(r"[A-Z][a-z]{2,10} [A-Z][a-z]{2,12}", fullmatch=True))
def test_names_are_never_accepted(name: str) -> None:
    try:
        validate_patient_code(name)
    except ValidationError:
        return
    raise AssertionError(f"accepted a name-like value: {name}")
