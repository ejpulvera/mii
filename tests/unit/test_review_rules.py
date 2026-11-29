import pytest

from mii.domain.review import BIRADS, check_override
from mii.domain.triage import Tier

REASON = "Dense tissue overlap; finding not seen on MLO."


def test_valid_override() -> None:
    check = check_override(Tier.HIGH, Tier.INTERMEDIATE, "4A", REASON)
    assert check.ok and not check.needs_confirmation


@pytest.mark.parametrize(
    ("tier", "birads", "reason", "problem"),
    [
        (None, "4A", REASON, "Choose your tier"),
        (Tier.HIGH, "4A", REASON, "same as the model"),
        (Tier.LOW, None, REASON, "BI-RADS"),
        (Tier.LOW, "7", REASON, "BI-RADS"),
        (Tier.LOW, "2", "too short", "at least 10"),
        (Tier.LOW, "2", "Patient 12-345678901-2 seen before", "PhilHealth"),
    ],
)
def test_override_needs_all_three(tier: Tier | None, birads: str | None, reason: str, problem: str) -> None:
    check = check_override(Tier.HIGH, tier, birads, reason)
    assert not check.ok and problem in " ".join(check.problems)


def test_high_to_low_needs_confirmation() -> None:
    assert check_override(Tier.HIGH, Tier.LOW, "2", REASON).needs_confirmation
    assert not check_override(Tier.INTERMEDIATE, Tier.LOW, "2", REASON).needs_confirmation


def test_birads_categories() -> None:
    assert list(BIRADS) == ["0", "1", "2", "3", "4A", "4B", "4C", "5", "6"]
