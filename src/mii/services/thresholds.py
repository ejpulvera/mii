"""Threshold proposals and approvals (FR-23). New thresholds apply to analyses that start after approval."""

from __future__ import annotations

import uuid

from sqlmodel import Session, col, select

from mii.db.models import ThresholdChange, utcnow
from mii.domain.audit import Action
from mii.domain.thresholds import ProposalStatus, ThresholdError, check_decision, check_proposal
from mii.domain.triage import Thresholds
from mii.services import audit, models_registry


def propose(session: Session, *, t_low: float, t_high: float, reason: str, by: uuid.UUID) -> ThresholdChange:
    mv = models_registry.active(session)
    if mv is None:
        raise ThresholdError("No model version is active.")
    if pending(session):
        raise ThresholdError("Another change is waiting for approval. Approve or reject it first.")
    new = check_proposal(Thresholds(mv.t_low, mv.t_high), t_low, t_high, reason)
    change = ThresholdChange(
        model_version_id=mv.model_version_id,
        old_t_low=mv.t_low,
        old_t_high=mv.t_high,
        t_low=new.t_low,
        t_high=new.t_high,
        reason=reason.strip(),
        proposed_by=by,
    )
    session.add(change)
    session.flush()
    audit.record(
        session,
        Action.CONFIGURATION,
        user_id=by,
        entity="thresholds",
        entity_id=mv.model_version_id,
        detail=f"proposed {mv.t_low}/{mv.t_high} -> {new.t_low}/{new.t_high}",
    )
    return change


def pending(session: Session) -> list[ThresholdChange]:
    return list(session.exec(select(ThresholdChange).where(ThresholdChange.status == ProposalStatus.PENDING.value)))


def history(session: Session, limit: int = 20) -> list[ThresholdChange]:
    return list(session.exec(select(ThresholdChange).order_by(col(ThresholdChange.proposed_at).desc()).limit(limit)))


def decide(session: Session, change_id: uuid.UUID, *, approve: bool, by: uuid.UUID) -> ThresholdChange:
    change = session.get(ThresholdChange, change_id)
    if change is None:
        raise ThresholdError("No such proposal.")
    check_decision(str(change.proposed_by), str(by), change.status)
    change.status = (ProposalStatus.APPROVED if approve else ProposalStatus.REJECTED).value
    change.decided_by, change.decided_at = by, utcnow()
    session.add(change)
    if approve:
        mv = models_registry.active(session)
        if mv is None or mv.model_version_id != change.model_version_id:
            raise ThresholdError("The active model changed since this was proposed. Propose again.")
        mv.t_low, mv.t_high = change.t_low, change.t_high
        session.add(mv)
    audit.record(
        session,
        Action.CONFIGURATION,
        user_id=by,
        entity="thresholds",
        entity_id=change.model_version_id,
        detail=f"{change.status} {change.t_low}/{change.t_high} (proposed by {change.proposed_by})",
    )
    return change
