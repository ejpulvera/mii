from datetime import UTC, datetime, timedelta

import pytest

from mii.domain.session_policy import IDLE_MINUTES, is_idle, locks_account, password_problem

T0 = datetime(2026, 11, 29, 9, 0, tzinfo=UTC)


@pytest.mark.parametrize(("minutes", "idle"), [(0, False), (14, False), (14.99, False), (15, True), (60, True)])
def test_idle_after_15_minutes(minutes: float, idle: bool) -> None:
    assert IDLE_MINUTES == 15
    assert is_idle(T0, T0 + timedelta(minutes=minutes)) is idle


@pytest.mark.parametrize(("failures", "locked"), [(0, False), (4, False), (5, True), (6, True)])
def test_lock_after_5_failures(failures: int, locked: bool) -> None:
    assert locks_account(failures) is locked


@pytest.mark.parametrize(
    ("password", "ok"),
    [("short", False), ("eleven char", False), ("twelve chars", True), ("x" * 128, True), ("x" * 129, False)],
)
def test_password_length(password: str, ok: bool) -> None:
    assert (password_problem(password) is None) is ok
