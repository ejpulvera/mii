import pytest

from mii.domain.analysis import case_tier, check_tier, contribution_shares
from mii.domain.triage import Thresholds, Tier

TH = Thresholds(0.165, 0.504)


@pytest.mark.parametrize(
    ("tiers", "expected"),
    [
        (["Low", "High"], Tier.HIGH),
        (["Intermediate", "Low"], Tier.INTERMEDIATE),
        (["Low"], Tier.LOW),
        ([], None),
    ],
)
def test_case_tier_is_the_higher_breast(tiers: list[str], expected: Tier | None) -> None:
    assert case_tier(tiers) is expected


def test_contribution_shares_sum_to_one() -> None:
    shares = contribution_shares({"EfficientNetB3": 0.0406, "DenseNet121": 0.0451, "ResNet50": 0.0210})
    assert abs(sum(shares.values()) - 1) < 1e-9
    assert round(shares["DenseNet121"], 2) == 0.42 and round(shares["ResNet50"], 2) == 0.20
    assert contribution_shares({"a": 0.0}) == {"a": 0.0}


def test_check_tier_rejects_a_disagreeing_service() -> None:
    assert check_tier(0.504, "High", TH) is Tier.HIGH
    with pytest.raises(ValueError, match="thresholds give High"):
        check_tier(0.504, "Intermediate", TH)
