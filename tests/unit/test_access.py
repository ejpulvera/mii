"""TC-02 decision table: every role x screen combination (FR-02)."""

import pytest

from mii.domain.access import HOME, PERMISSIONS, Role, Screen, allowed, home

T, R, A, D = Role.TECHNOLOGIST, Role.RADIOLOGIST, Role.ADMINISTRATOR, Role.MODEL_DEVELOPER

# Expected access, written out by hand so a change to PERMISSIONS has to be made twice on purpose.
EXPECTED = {
    Screen.WORKLIST: {T, R},
    Screen.REGISTER_CASE: {T},
    Screen.CASE_RESULT: {R},
    Screen.HISTORY: {R, A},
    Screen.MODEL_CARD: {T, R, A, D},
    Screen.ADMIN: {A},
    Screen.MODEL_ADMIN: {D},
}


@pytest.mark.parametrize("screen", list(Screen))
@pytest.mark.parametrize("role", list(Role))
def test_decision_table(role: Role, screen: Screen) -> None:
    assert allowed(role, screen) is (role in EXPECTED[screen])


def test_every_screen_is_in_the_table() -> None:
    assert set(PERMISSIONS) == set(Screen) == set(EXPECTED)


@pytest.mark.parametrize("role", [None, "", "superuser", "ADMINISTRATOR"])
def test_unknown_roles_are_never_allowed(role: str | None) -> None:
    assert not any(allowed(role, s) for s in Screen)


@pytest.mark.parametrize("role", list(Role))
def test_each_role_may_open_its_home(role: Role) -> None:
    assert allowed(role, home(role))
    assert HOME[role] is home(role.value)
