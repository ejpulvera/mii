from datetime import date

from hypothesis import given
from hypothesis import strategies as st

from mii.domain.triage import Tier
from mii.domain.worklist import Row, filter_rows, order

TODAY = date(2026, 11, 30)


def row(code: str, tier: Tier, p: float, reviewed: bool = False, completed: date = TODAY) -> Row:
    return Row(code, code, "PT-2026-" + code[-4:], tier, p, TODAY, completed, reviewed)


ROWS = [
    row("C-0001", Tier.LOW, 0.06),
    row("C-0002", Tier.HIGH, 0.78),
    row("C-0003", Tier.INTERMEDIATE, 0.44),
    row("C-0004", Tier.HIGH, 0.91),
    row("C-0005", Tier.LOW, 0.12, reviewed=True),
    row("C-0006", Tier.INTERMEDIATE, 0.30, completed=date(2026, 10, 1)),
]


def codes(rows: list[Row]) -> list[str]:
    return [r.case_code for r in rows]


def test_worst_first_and_low_never_hidden() -> None:
    assert codes(filter_rows(ROWS, today=TODAY)) == ["C-0004", "C-0002", "C-0003", "C-0006", "C-0001"]


def test_filters() -> None:
    assert codes(filter_rows(ROWS, tier="Low", today=TODAY)) == ["C-0001"]
    assert codes(filter_rows(ROWS, status="Reviewed", today=TODAY)) == ["C-0005"]
    assert len(filter_rows(ROWS, status="All statuses", today=TODAY)) == 6
    assert codes(filter_rows(ROWS, window="Last 7 days", today=TODAY)) == ["C-0004", "C-0002", "C-0003", "C-0001"]
    assert codes(filter_rows(ROWS, search="0003", today=TODAY)) == ["C-0003"]


@given(st.lists(st.tuples(st.sampled_from(list(Tier)), st.floats(0, 1)), max_size=30))
def test_order_is_by_tier_then_probability(items: list[tuple[Tier, float]]) -> None:
    rank = {Tier.HIGH: 0, Tier.INTERMEDIATE: 1, Tier.LOW: 2}
    ordered = order(row(f"C-{i:04d}", t, p) for i, (t, p) in enumerate(items))
    keys = [(rank[r.tier], -r.probability) for r in ordered]
    assert keys == sorted(keys)
