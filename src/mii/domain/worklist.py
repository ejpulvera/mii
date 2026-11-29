"""Worklist order and filters (FR-12, FR-13). Low-tier cases are never hidden by default (style guide rule 1)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta

from mii.domain.triage import Tier, worklist_key


@dataclass(frozen=True)
class Row:
    case_id: str
    case_code: str
    patient_code: str
    tier: Tier
    probability: float  # of the breast that set the case tier
    exam_date: date
    completed: date
    reviewed: bool


DATE_WINDOWS = {"Today": 0, "Last 7 days": 7, "Last 30 days": 30, "All dates": None}
STATUSES = ("Awaiting read", "Reviewed", "All statuses")


def order(rows: Iterable[Row]) -> list[Row]:
    """High, Intermediate, Low; within a tier, higher probability first."""
    return sorted(rows, key=lambda r: worklist_key(r.tier, r.probability))


def filter_rows(
    rows: Iterable[Row],
    *,
    tier: str = "All",
    status: str = "Awaiting read",
    window: str = "All dates",
    search: str = "",
    today: date | None = None,
) -> list[Row]:
    today = today or date.today()
    days = DATE_WINDOWS[window]
    q = search.strip().upper()
    out = []
    for r in rows:
        if tier != "All" and r.tier.value != tier:
            continue
        if status == "Awaiting read" and r.reviewed or status == "Reviewed" and not r.reviewed:
            continue
        if days is not None and r.completed < today - timedelta(days=days):
            continue
        if q and q not in r.case_code and q not in r.patient_code:
            continue
        out.append(r)
    return order(out)
