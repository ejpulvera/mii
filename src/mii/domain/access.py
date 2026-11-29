"""Roles and the role x screen decision table (FR-02, TC-02). Pure Python: no framework imports."""

from __future__ import annotations

from enum import StrEnum


class Role(StrEnum):
    TECHNOLOGIST = "technologist"
    RADIOLOGIST = "radiologist"
    ADMINISTRATOR = "administrator"
    MODEL_DEVELOPER = "model_developer"


class Screen(StrEnum):
    WORKLIST = "worklist"  # W2
    REGISTER_CASE = "register_case"  # W3
    CASE_RESULT = "case_result"  # W4-W6
    HISTORY = "history"  # W7
    MODEL_CARD = "model_card"  # W8
    ADMIN = "admin"  # W9
    MODEL_ADMIN = "model_admin"  # bundle upload and activation (FR-24)


_R, _T, _A, _D = Role.RADIOLOGIST, Role.TECHNOLOGIST, Role.ADMINISTRATOR, Role.MODEL_DEVELOPER

# Decision table: who may open each screen and call its API endpoints. Everything else is HTTP 403.
PERMISSIONS: dict[Screen, frozenset[Role]] = {
    Screen.WORKLIST: frozenset({_R, _T}),
    Screen.REGISTER_CASE: frozenset({_T}),
    Screen.CASE_RESULT: frozenset({_R}),
    Screen.HISTORY: frozenset({_R, _A}),
    Screen.MODEL_CARD: frozenset({_R, _T, _A, _D}),
    Screen.ADMIN: frozenset({_A}),
    Screen.MODEL_ADMIN: frozenset({_D}),
}

# Screen each role lands on after signing in (FR-01: "the role's home screen").
HOME: dict[Role, Screen] = {
    _T: Screen.REGISTER_CASE,
    _R: Screen.WORKLIST,
    _A: Screen.ADMIN,
    _D: Screen.MODEL_ADMIN,
}


def allowed(role: Role | str | None, screen: Screen) -> bool:
    """True if the role may open the screen. Unknown or missing roles are never allowed."""
    if role is None:
        return False
    try:
        return Role(role) in PERMISSIONS[screen]
    except ValueError:
        return False


def home(role: Role | str) -> Screen:
    return HOME[Role(role)]
