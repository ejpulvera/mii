"""Radiologist review (FR-17). Accept needs the reader's BI-RADS category, so every finalised case carries one and
reader and model can be compared on it; an override also needs a different tier and a reason (style guide rule 6)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from mii.domain.triage import Tier
from mii.domain.validators import PHILHEALTH_LIKE

# ACR BI-RADS assessment categories for mammography (5th edition)
BIRADS = {
    "0": "0 · incomplete, needs more imaging",
    "1": "1 · negative",
    "2": "2 · benign",
    "3": "3 · probably benign",
    "4A": "4A · low suspicion",
    "4B": "4B · moderate suspicion",
    "4C": "4C · high suspicion",
    "5": "5 · highly suggestive of malignancy",
    "6": "6 · known biopsy-proven malignancy",
}
MIN_REASON = 10


class Decision(StrEnum):
    ACCEPT = "accept"
    OVERRIDE = "override"


@dataclass(frozen=True)
class OverrideCheck:
    problems: tuple[str, ...]
    needs_confirmation: bool  # High lowered to Low (friction matches risk)

    @property
    def ok(self) -> bool:
        return not self.problems


def check_accept(birads: str | None) -> tuple[str, ...]:
    return () if birads in BIRADS else ("Choose a BI-RADS category.",)


def check_override(
    model_tier: Tier | str, reader_tier: Tier | str | None, birads: str | None, reason: str
) -> OverrideCheck:
    problems: list[str] = []
    if reader_tier is None:
        problems.append("Choose your tier.")
    elif Tier(reader_tier) is Tier(model_tier):
        problems.append("Your tier is the same as the model's. Use Accept tier instead.")
    if birads not in BIRADS:
        problems.append("Choose a BI-RADS category.")
    text = reason.strip()
    if len(text) < MIN_REASON:
        problems.append(f"Give a reason of at least {MIN_REASON} characters.")
    elif PHILHEALTH_LIKE.search(text):
        problems.append("The reason looks like it contains a PhilHealth number. Remove it.")
    lowered = reader_tier is not None and Tier(model_tier) is Tier.HIGH and Tier(reader_tier) is Tier.LOW
    return OverrideCheck(tuple(problems), lowered)
