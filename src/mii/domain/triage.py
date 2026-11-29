"""Tier assignment (FR-10). Thresholds come from the active model bundle (bundle.json)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class Tier(StrEnum):
    HIGH = "High"
    INTERMEDIATE = "Intermediate"
    LOW = "Low"


TIER_ORDER = {Tier.HIGH: 0, Tier.INTERMEDIATE: 1, Tier.LOW: 2}
TIER_SHAPE = {Tier.HIGH: "triangle", Tier.INTERMEDIATE: "diamond", Tier.LOW: "circle"}  # never colour alone


@dataclass(frozen=True)
class Thresholds:
    t_low: float
    t_high: float

    def __post_init__(self) -> None:
        if not 0.0 <= self.t_low <= self.t_high <= 1.0:  # equal thresholds = no Intermediate tier
            raise ValueError("thresholds must satisfy 0 <= t_low <= t_high <= 1")


def assign_tier(p: float, th: Thresholds) -> Tier:
    """High if p >= t_high, Low if p < t_low, Intermediate otherwise."""
    if not 0.0 <= p <= 1.0:
        raise ValueError("probability must be in [0, 1]")
    if p >= th.t_high:
        return Tier.HIGH
    if p < th.t_low:
        return Tier.LOW
    return Tier.INTERMEDIATE


def worklist_key(tier: Tier, p: float) -> tuple[int, float]:
    """Sort key for the worklist (FR-12): tier first, then higher probability first."""
    return (TIER_ORDER[tier], -p)
