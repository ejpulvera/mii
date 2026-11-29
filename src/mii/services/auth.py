"""Sign-in, lockout and user accounts (FR-01, FR-03; account creation and unlock for administrators)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlmodel import Session, select

from mii.db.models import User, utcnow
from mii.domain.access import Role
from mii.domain.audit import Action
from mii.domain.session_policy import locks_account, password_problem
from mii.services import audit
from mii.services.passwords import hash_password, needs_rehash, verify_password

# One message for every failure (FR-01): never says whether the e-mail or the password was wrong,
# or whether the account exists. It still tells a locked-out user what to do.
GENERIC_FAILURE = (
    "The e-mail or password is not correct. After 5 wrong attempts the account locks; "
    "if that has happened, ask your administrator to unlock it."
)


class AccountError(ValueError):
    """Raised with a message that says what to fix."""


@dataclass(frozen=True)
class SignInResult:
    ok: bool
    user: User | None = None
    message: str = ""


def normalise_email(email: str) -> str:
    return email.strip().lower()


def find_user(session: Session, email: str) -> User | None:
    return session.exec(select(User).where(User.email == normalise_email(email))).first()


def authenticate(session: Session, email: str, password: str) -> SignInResult:
    user = find_user(session, email)
    if user is None:
        verify_password(None, password)  # same work as a real check
        audit.record(session, Action.SIGN_IN_FAILED, entity="user", detail="unknown e-mail")
        return SignInResult(False, message=GENERIC_FAILURE)

    if not user.is_active or user.locked_at is not None:
        reason = "deactivated" if not user.is_active else "locked"
        audit.record(
            session,
            Action.SIGN_IN_REFUSED,
            user_id=user.user_id,
            entity="user",
            entity_id=str(user.user_id),
            detail=reason,
        )
        return SignInResult(False, message=GENERIC_FAILURE)

    if not verify_password(user.password_hash, password):
        user.failed_sign_ins += 1
        audit.record(
            session,
            Action.SIGN_IN_FAILED,
            user_id=user.user_id,
            entity="user",
            entity_id=str(user.user_id),
            detail=f"attempt {user.failed_sign_ins}",
        )
        if locks_account(user.failed_sign_ins):
            user.locked_at = utcnow()
            audit.record(
                session,
                Action.ACCOUNT_LOCKED,
                user_id=user.user_id,
                entity="user",
                entity_id=str(user.user_id),
                detail=f"after {user.failed_sign_ins} failed sign-ins",
            )
        session.add(user)
        return SignInResult(False, message=GENERIC_FAILURE)

    user.failed_sign_ins = 0
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    session.add(user)
    audit.record(session, Action.SIGN_IN, user_id=user.user_id, entity="user", entity_id=str(user.user_id))
    return SignInResult(True, user=user)


def create_user(
    session: Session, *, email: str, full_name: str, role: Role | str, password: str, by: uuid.UUID | None = None
) -> User:
    email = normalise_email(email)
    if "@" not in email or len(email) > 254:
        raise AccountError("Enter a valid e-mail address.")
    if not full_name.strip():
        raise AccountError("Enter the person's name.")
    try:
        role = Role(role)
    except ValueError as exc:
        raise AccountError(f"Role must be one of: {', '.join(r.value for r in Role)}.") from exc
    if (problem := password_problem(password)) is not None:
        raise AccountError(problem)
    if find_user(session, email) is not None:
        raise AccountError("An account with this e-mail already exists.")
    user = User(email=email, full_name=full_name.strip(), role=role.value, password_hash=hash_password(password))
    session.add(user)
    session.flush()
    audit.record(
        session, Action.CREATE, user_id=by, entity="user", entity_id=str(user.user_id), detail=f"role {role.value}"
    )
    return user


def unlock_user(session: Session, email: str, *, by: uuid.UUID | None = None) -> User:
    user = find_user(session, email)
    if user is None:
        raise AccountError("No account with this e-mail.")
    user.failed_sign_ins = 0
    user.locked_at = None
    session.add(user)
    audit.record(session, Action.ACCOUNT_UNLOCKED, user_id=by, entity="user", entity_id=str(user.user_id))
    return user


def get_user(session: Session, user_id: str | uuid.UUID) -> User | None:
    try:
        return session.get(User, uuid.UUID(str(user_id)))
    except ValueError:
        return None


def session_role(session: Session, user_id: str | uuid.UUID) -> str | None:
    """The role a signed-in session has on this request (FR-22: changes apply at the next request).
    None means the session must end: the account was removed, deactivated or locked."""
    user = get_user(session, user_id)
    if user is None or not user.is_active or user.locked_at is not None:
        return None
    return user.role
