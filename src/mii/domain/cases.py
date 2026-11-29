"""Case life cycle (FR-04 to FR-07)."""

from __future__ import annotations

from enum import StrEnum


class Status(StrEnum):
    DRAFT = "draft"  # registered; images missing or failing the check
    READY = "ready"  # every image passed; analysis can start (Sprint 3 queues it)
    QUEUED = "queued"
    ANALYSING = "analysing"
    COMPLETED = "completed"  # on the worklist, awaiting the radiologist's read
    REVIEWED = "reviewed"  # accepted or overridden by a radiologist (FR-17)
    FAILED = "failed"


DENSITIES = ("A", "B", "C", "D")  # BI-RADS breast density; None = unknown
EDITABLE = {Status.DRAFT, Status.READY}  # images can be added or replaced only before analysis
