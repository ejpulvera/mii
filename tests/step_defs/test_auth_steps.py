"""Steps for auth.feature and audit.feature. They call the same services the sign-in page uses."""

from __future__ import annotations

from typing import Any

import pytest
from pytest_bdd import given, parsers, scenarios, then, when
from sqlalchemy import Engine, func, select, text
from sqlalchemy.exc import DBAPIError

from mii.db.models import AuditLog
from mii.db.session import session_scope
from mii.domain.access import HOME, Role
from mii.domain.audit import Action
from mii.services import audit
from mii.services.auth import GENERIC_FAILURE, authenticate, create_user, find_user, unlock_user

# every scenario runs on each database backend (SQLite, and PostgreSQL when available)
pytestmark = pytest.mark.usefixtures("db")
scenarios("auth.feature", "audit.feature")

STRONG = "a long technologist password"


@pytest.fixture
def ctx(db: Engine) -> dict[str, Any]:
    return {}


@given(parsers.parse('a radiologist account "{email}" with password "{password}"'))
def radiologist(ctx: dict[str, Any], email: str, password: str) -> None:
    with session_scope() as s:
        create_user(s, email=email, full_name="R. Santos", role=Role.RADIOLOGIST, password=password)


@given("an empty audit log")
def empty_log(ctx: dict[str, Any]) -> None:
    with session_scope() as s:
        assert s.scalar(select(func.count()).select_from(AuditLog)) == 0


@given("an audit row exists", target_fixture="row_id")
def audit_row(ctx: dict[str, Any]) -> int:
    with session_scope() as s:
        row = audit.record(s, Action.VIEW, entity="case", entity_id="C-1")
        assert row.event_id is not None
        return row.event_id


@given(parsers.parse('the account "{email}" is deactivated'))
def deactivate(ctx: dict[str, Any], email: str) -> None:
    with session_scope() as s:
        user = find_user(s, email)
        assert user is not None
        user.is_active = False
        s.add(user)


@when(parsers.parse('an administrator creates the account "{email}"'))
def admin_creates(ctx: dict[str, Any], email: str) -> None:
    with session_scope() as s:
        create_user(s, email=email, full_name="T. Cruz", role=Role.TECHNOLOGIST, password=STRONG)


@when(parsers.parse('someone signs in with "{email}" and "{password}"'))
def sign_in(ctx: dict[str, Any], email: str, password: str) -> None:
    with session_scope() as s:
        result = authenticate(s, email, password)
        ctx["result"] = result
        ctx["role"] = result.user.role if result.user else None


@given(parsers.parse('someone entered a wrong password {n:d} times for "{email}"'))
@when(parsers.parse('someone enters a wrong password {n:d} times for "{email}"'))
def wrong_passwords(ctx: dict[str, Any], n: int, email: str) -> None:
    for _ in range(n):
        with session_scope() as s:
            assert not authenticate(s, email, "definitely the wrong one").ok


@when(parsers.parse('an administrator unlocks "{email}"'))
def unlock(ctx: dict[str, Any], email: str) -> None:
    with session_scope() as s:
        unlock_user(s, email)


@then("sign-in succeeds")
def succeeds(ctx: dict[str, Any]) -> None:
    assert ctx["result"].ok


@then(parsers.parse('the home screen is "{screen}"'))
def home_screen(ctx: dict[str, Any], screen: str) -> None:
    assert HOME[Role(ctx["role"])].value == screen


@then("sign-in fails with the generic message")
def fails(ctx: dict[str, Any]) -> None:
    assert not ctx["result"].ok
    assert ctx["result"].message == GENERIC_FAILURE


@then(parsers.parse('the account "{email}" is locked'))
def is_locked(ctx: dict[str, Any], email: str) -> None:
    with session_scope() as s:
        user = find_user(s, email)
        assert user is not None and user.locked_at is not None


@then(parsers.parse('the account "{email}" is not locked'))
def not_locked(ctx: dict[str, Any], email: str) -> None:
    with session_scope() as s:
        user = find_user(s, email)
        assert user is not None and user.locked_at is None and user.failed_sign_ins == 4


@then(parsers.parse('the audit log has {n:d} "{action}" row'))
@then(parsers.parse('the audit log has {n:d} "{action}" rows'))
def count_action(ctx: dict[str, Any], n: int, action: str) -> None:
    with session_scope() as s:
        assert s.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.action == action)) == n


@then(parsers.parse("the audit log has {n:d} rows in total"))
def count_all(ctx: dict[str, Any], n: int) -> None:
    with session_scope() as s:
        assert s.scalar(select(func.count()).select_from(AuditLog)) == n


@then("changing the row is rejected by the database")
def update_rejected(row_id: int) -> None:
    with pytest.raises(DBAPIError, match="append-only"), session_scope() as s:
        s.execute(text("UPDATE audit_log SET detail = 'edited' WHERE event_id = :i"), {"i": row_id})


@then("deleting the row is rejected by the database")
def delete_rejected(row_id: int) -> None:
    with pytest.raises(DBAPIError, match="append-only"), session_scope() as s:
        s.execute(text("DELETE FROM audit_log WHERE event_id = :i"), {"i": row_id})
