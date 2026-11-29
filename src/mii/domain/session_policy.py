"""Session lock and account lockout rules (FR-03, TC-03)."""

from __future__ import annotations

from datetime import datetime, timedelta

MAX_FAILED_SIGN_INS = 5  # the 5th wrong password locks the account; the 6th attempt is refused
IDLE_MINUTES = 15
MIN_PASSWORD_LENGTH = 12  # OWASP ASVS L1 (2.1.1); no composition rules (2.1.9)
MAX_PASSWORD_LENGTH = 128


def is_idle(last_seen: datetime, now: datetime, idle_minutes: int = IDLE_MINUTES) -> bool:
    """True once the session has been idle for idle_minutes or longer."""
    return now - last_seen >= timedelta(minutes=idle_minutes)


def locks_account(failed_sign_ins: int) -> bool:
    """True when this many consecutive failures must lock the account."""
    return failed_sign_ins >= MAX_FAILED_SIGN_INS


def password_problem(password: str) -> str | None:
    """None if the password is acceptable, otherwise a message that says how to fix it."""
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Use at least {MIN_PASSWORD_LENGTH} characters. A short sentence is easy to remember."
    if len(password) > MAX_PASSWORD_LENGTH:
        return f"Use at most {MAX_PASSWORD_LENGTH} characters."
    return None
