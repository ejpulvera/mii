"""Page guard (FR-02, FR-03): signed-out -> sign-in, idle -> sign-in, wrong role -> 403."""

from datetime import UTC, datetime, timedelta

from mii.domain.access import Screen
from mii.web.guard import PATHS, decide

NOW = datetime(2026, 11, 29, 9, 0, tzinfo=UTC)


def state(role: str = "radiologist", idle_min: float = 1) -> dict[str, str]:
    return {"user_id": "u1", "role": role, "last_seen": (NOW - timedelta(minutes=idle_min)).isoformat()}


def test_signed_out_goes_to_sign_in() -> None:
    assert decide({}, Screen.WORKLIST, at=NOW).kind == "login"


def test_idle_goes_to_sign_in() -> None:
    d = decide(state(idle_min=15), Screen.WORKLIST, at=NOW)
    assert (d.kind, d.reason) == ("login", "idle")


def test_wrong_role_is_forbidden() -> None:
    assert decide(state(role="technologist"), Screen.ADMIN, at=NOW).kind == "forbidden"


def test_right_role_is_allowed() -> None:
    assert decide(state(), Screen.WORKLIST, at=NOW).kind == "allow"


def test_every_screen_has_a_path() -> None:
    assert set(PATHS) == set(Screen) and len(set(PATHS.values())) == len(PATHS)
