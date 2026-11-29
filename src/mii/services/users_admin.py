"""User administration (FR-22). Changes apply at the user's next request (the role is read on every request)."""

from __future__ import annotations

import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlmodel import Session, col, func, select

from mii.db.models import AuditLog, User
from mii.domain.access import Role
from mii.domain.audit import Action
from mii.services import audit
from mii.services.auth import AccountError, create_user, unlock_user


@dataclass(frozen=True)
class UserRow:
    user_id: uuid.UUID
    full_name: str
    email: str
    role: str
    status: str  # Active | Locked | Deactivated
    last_active: datetime | None


def list_users(session: Session) -> list[UserRow]:
    last = dict(
        session.exec(
            select(AuditLog.user_id, func.max(AuditLog.at)).where(AuditLog.action == Action.SIGN_IN.value)
            .group_by(col(AuditLog.user_id))
        ).all()
    )  # fmt: skip
    rows = []
    for u in session.exec(select(User).order_by(col(User.full_name))):
        status = "Deactivated" if not u.is_active else "Locked" if u.locked_at is not None else "Active"
        rows.append(UserRow(u.user_id, u.full_name, u.email, u.role, status, last.get(u.user_id)))
    return rows


def temporary_password() -> str:
    """Four random words' worth of entropy, easy to read out once; the user should change it."""
    return "-".join(secrets.token_urlsafe(4) for _ in range(4))


def invite(session: Session, *, email: str, full_name: str, role: str, by: uuid.UUID) -> tuple[User, str]:
    password = temporary_password()
    return create_user(session, email=email, full_name=full_name, role=role, password=password, by=by), password


def _active_admins(session: Session) -> int:
    return len(
        list(session.exec(select(User).where(User.role == Role.ADMINISTRATOR.value, col(User.is_active).is_(True))))
    )


def _user(session: Session, user_id: uuid.UUID) -> User:
    user = session.get(User, user_id)
    if user is None:
        raise AccountError("No such user.")
    return user


def set_role(session: Session, user_id: uuid.UUID, role: str, *, by: uuid.UUID) -> User:
    user = _user(session, user_id)
    new = Role(role)
    if user.role == Role.ADMINISTRATOR.value and new is not Role.ADMINISTRATOR and _active_admins(session) <= 1:
        raise AccountError("This is the last active administrator. Make someone else an administrator first.")
    old = user.role
    user.role = new.value
    session.add(user)
    audit.record(
        session,
        Action.CONFIGURATION,
        user_id=by,
        entity="user",
        entity_id=str(user.user_id),
        detail=f"role {old} -> {new.value}",
    )
    return user


def set_active(session: Session, user_id: uuid.UUID, active: bool, *, by: uuid.UUID) -> User:
    user = _user(session, user_id)
    if not active and user.user_id == by:
        raise AccountError("You can't deactivate your own account.")
    if not active and user.role == Role.ADMINISTRATOR.value and _active_admins(session) <= 1:
        raise AccountError("This is the last active administrator.")
    user.is_active = active
    session.add(user)
    audit.record(
        session,
        Action.CONFIGURATION,
        user_id=by,
        entity="user",
        entity_id=str(user.user_id),
        detail="reactivated" if active else "deactivated",
    )
    return user


def unlock(session: Session, user_id: uuid.UUID, *, by: uuid.UUID) -> User:
    return unlock_user(session, _user(session, user_id).email, by=by)
