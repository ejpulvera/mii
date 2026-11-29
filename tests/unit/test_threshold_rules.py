import pytest

from mii.domain.thresholds import ThresholdError, check_decision, check_proposal
from mii.domain.triage import Thresholds

NOW = Thresholds(0.165, 0.504)
WHY = "Local calibration on 400 Cebu screening exams."


def test_valid_proposal() -> None:
    assert check_proposal(NOW, 0.15, 0.48, WHY) == Thresholds(0.15, 0.48)


@pytest.mark.parametrize(
    ("low", "high", "reason", "message"),
    [
        (0.6, 0.5, WHY, "t_low ≤ t_high"),
        (0.165, 0.504, WHY, "current thresholds"),
        (0.1, 0.4, "short", "10 characters"),
    ],
)
def test_bad_proposals(low: float, high: float, reason: str, message: str) -> None:
    with pytest.raises(ThresholdError, match=message):
        check_proposal(NOW, low, high, reason)


def test_second_administrator_rule() -> None:
    check_decision("a", "b", "pending")
    with pytest.raises(ThresholdError, match="second administrator"):
        check_decision("a", "a", "pending")
    with pytest.raises(ThresholdError, match="already been decided"):
        check_decision("a", "b", "approved")
