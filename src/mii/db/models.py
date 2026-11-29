"""SQLModel tables (SRS ERD). Sprint 1: user and audit_log. Change a table only with a new Alembic migration."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import BigInteger, Column, DateTime, Integer
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(UTC)


class User(SQLModel, table=True):
    # "user" is a reserved word in PostgreSQL, so the ERD's user table is stored as app_user.
    __tablename__ = "app_user"

    user_id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    full_name: str = Field(max_length=120)
    email: str = Field(max_length=254, unique=True, index=True)  # stored lower-case
    role: str = Field(max_length=32)  # a mii.domain.access.Role value
    password_hash: str = Field(max_length=255)  # Argon2id
    is_active: bool = True
    failed_sign_ins: int = 0
    locked_at: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True), nullable=True))
    created_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime(timezone=True), nullable=False))


class AuditLog(SQLModel, table=True):
    """Append-only: the database rejects UPDATE, DELETE and TRUNCATE (see append_only.py)."""

    __tablename__ = "audit_log"

    event_id: int | None = Field(
        default=None,
        sa_column=Column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True),
    )
    user_id: uuid.UUID | None = Field(default=None, foreign_key="app_user.user_id", index=True)
    action: str = Field(max_length=40, index=True)
    entity: str = Field(default="", max_length=40)
    entity_id: str = Field(default="", max_length=64)
    detail: str = Field(default="", max_length=500)  # never patient identifiers or passwords
    at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime(timezone=True), nullable=False, index=True))
