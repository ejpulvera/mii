import pytest

from mii.domain.triage import Thresholds, Tier, assign_tier, worklist_key

TH = Thresholds(0.165, 0.504)  # mii-cbis-3.0


@pytest.mark.parametrize(
    ("p", "tier"),
    [
        (0.0, Tier.LOW),
        (0.164, Tier.LOW),
        (0.165, Tier.INTERMEDIATE),
        (0.503, Tier.INTERMEDIATE),
        (0.504, Tier.HIGH),
        (1.0, Tier.HIGH),
    ],
)
def test_boundaries(p: float, tier: Tier) -> None:
    assert assign_tier(p, TH) is tier


@pytest.mark.parametrize("p", [-0.01, 1.01])
def test_rejects_out_of_range(p: float) -> None:
    with pytest.raises(ValueError):
        assign_tier(p, TH)


def test_invalid_thresholds() -> None:
    with pytest.raises(ValueError):
        Thresholds(0.7, 0.6)


def test_worklist_order_keeps_low_cases() -> None:
    cases = [("a", 0.06), ("b", 0.91), ("c", 0.44), ("d", 0.78)]
    ordered = sorted(cases, key=lambda c: worklist_key(assign_tier(c[1], TH), c[1]))
    assert [c[0] for c in ordered] == ["b", "d", "c", "a"]
    assert len(ordered) == len(cases)  # nothing hidden
