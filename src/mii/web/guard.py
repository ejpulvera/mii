"""Who may see a page right now (FR-02, FR-03). Kept free of NiceGUI so the decision table is easy to test."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal

from mii.domain.access import Screen, allowed
from mii.domain.session_policy import IDLE_MINUTES, is_idle

PATHS: dict[Screen, str] = {
    Screen.WORKLIST: "/worklist",
    Screen.REGISTER_CASE: "/cases/new",
    Screen.CASE_RESULT: "/cases",
    Screen.HISTORY: "/history",
    Screen.MODEL_CARD: "/model",
    Screen.ADMIN: "/admin",
    Screen.MODEL_ADMIN: "/models",
}


@dataclass(frozen=True)
class Decision:
    kind: Literal["allow", "login", "forbidden"]
    reason: str = ""


def now() -> datetime:
    """The clock the guard uses; tests replace it to simulate 15 idle minutes."""
    return datetime.now(UTC)


def decide(state: Mapping[str, Any], screen: Screen, *, at: datetime, idle_minutes: int = IDLE_MINUTES) -> Decision:
    """state is the signed-in user's session: user_id, role and last_seen (ISO time)."""
    if not state.get("user_id"):
        return Decision("login", "signed_out")
    last_seen = state.get("last_seen")
    if last_seen and is_idle(datetime.fromisoformat(last_seen), at, idle_minutes):
        return Decision("login", "idle")
    if not allowed(state.get("role"), screen):
        return Decision("forbidden")
    return Decision("allow")
