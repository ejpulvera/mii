"""Analysis results (FR-07, FR-10): retries, case tier, contribution shares."""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from mii.domain.triage import TIER_ORDER, Thresholds, Tier, assign_tier

MAX_RETRIES = 3  # FR-07: a failed analysis is retried up to 3 times, then the case is flagged


def case_tier(breast_tiers: Iterable[Tier | str]) -> Tier | None:
    """FR-10: the case tier is the higher (more urgent) of its breasts' tiers."""
    tiers = [Tier(t) for t in breast_tiers]
    return min(tiers, key=TIER_ORDER.__getitem__) if tiers else None


def contribution_shares(raw: Mapping[str, float]) -> dict[str, float]:
    """The API reports each CNN's raw importance; screens show its share of the total (they sum to 1)."""
    total = sum(max(float(v), 0.0) for v in raw.values())
    if total <= 0:
        return {k: 0.0 for k in raw}
    return {k: max(float(v), 0.0) / total for k, v in raw.items()}


def check_tier(probability: float, tier: str, thresholds: Thresholds) -> Tier:
    """The service's tier must agree with the rule applied here to its own calibrated probability."""
    expected = assign_tier(probability, thresholds)
    if Tier(tier) is not expected:
        raise ValueError(f"inference returned tier {tier} for p={probability}; the thresholds give {expected.value}")
    return expected
