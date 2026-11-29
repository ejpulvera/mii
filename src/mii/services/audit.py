"""Audit service (FR-20). Writes only: there is deliberately no update or delete function."""

from __future__ import annotations

import uuid

from sqlmodel import Session, col, select

from mii.db.models import AuditLog
from mii.domain.audit import Action


def record(
    session: Session,
    action: Action,
    *,
    user_id: uuid.UUID | None = None,
    entity: str = "",
    entity_id: str = "",
    detail: str = "",
) -> AuditLog:
    """Add one audit row in the caller's transaction (it is saved together with the change it describes)."""
    row = AuditLog(user_id=user_id, action=action.value, entity=entity, entity_id=entity_id, detail=detail[:500])
    session.add(row)
    session.flush()
    return row


def recent(session: Session, limit: int = 100) -> list[AuditLog]:
    return list(session.exec(select(AuditLog).order_by(col(AuditLog.event_id).desc()).limit(limit)))
