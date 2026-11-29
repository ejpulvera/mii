"""Audit actions (FR-20). Every create, view, analysis, review, export and configuration action is one row."""

from __future__ import annotations

from enum import StrEnum


class Action(StrEnum):
    SIGN_IN = "sign_in"
    SIGN_IN_FAILED = "sign_in_failed"
    SIGN_IN_REFUSED = "sign_in_refused"  # account locked or deactivated
    ACCOUNT_LOCKED = "account_locked"
    ACCOUNT_UNLOCKED = "account_unlocked"
    SIGN_OUT = "sign_out"
    SESSION_LOCKED = "session_locked"  # idle for 15 minutes
    ACCESS_DENIED = "access_denied"  # HTTP 403
    CREATE = "create"
    DELETE = "delete"  # a draft image replaced or removed before analysis
    VIEW = "view"
    ANALYSIS = "analysis"
    REVIEW = "review"
    EXPORT = "export"
    CONFIGURATION = "configuration"
