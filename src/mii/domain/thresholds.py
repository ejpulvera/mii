"""Threshold changes (FR-23, NFR-12 local recalibration): proposed by one administrator, approved by another."""

from __future__ import annotations

from enum import StrEnum

from mii.domain.triage import Thresholds


class ProposalStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class ThresholdError(ValueError):
    """The proposal or decision is not allowed; the message says why."""


def check_proposal(current: Thresholds, t_low: float, t_high: float, reason: str) -> Thresholds:
    try:
        new = Thresholds(round(float(t_low), 4), round(float(t_high), 4))
    except ValueError as exc:
        raise ThresholdError("Thresholds must satisfy 0 ≤ t_low ≤ t_high ≤ 1.") from exc
    if (new.t_low, new.t_high) == (round(current.t_low, 4), round(current.t_high, 4)):
        raise ThresholdError("These are the current thresholds; nothing would change.")
    if len(reason.strip()) < 10:
        raise ThresholdError("Explain the change in at least 10 characters (for example the local calibration study).")
    return new


def check_decision(proposed_by: str, decided_by: str, status: str) -> None:
    if status != ProposalStatus.PENDING:
        raise ThresholdError("This proposal has already been decided.")
    if proposed_by == decided_by:
        raise ThresholdError("A second administrator must approve or reject this change.")
