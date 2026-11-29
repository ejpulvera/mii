"""Alembic migrations create the same schema as the models, including the append-only triggers (FR-20)."""

from __future__ import annotations

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, inspect, text
from sqlalchemy.exc import DBAPIError
from sqlmodel import SQLModel

ROOT = Path(__file__).resolve().parents[2]


def _alembic(engine: Engine, monkeypatch: pytest.MonkeyPatch) -> Config:
    monkeypatch.setenv("MII_DATABASE_URL", engine.url.render_as_string(hide_password=False))
    return Config(str(ROOT / "alembic.ini"))


def test_upgrade_and_downgrade(db: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    SQLModel.metadata.drop_all(db)  # start from an empty database instead of create_all()
    cfg = _alembic(db, monkeypatch)
    command.upgrade(cfg, "head")
    tables = set(inspect(db).get_table_names())
    assert {
        "app_user",
        "audit_log",
        "patient",
        "exam_case",
        "case_image",
        "model_version",
        "breast_result",
        "review",
        "alembic_version",
    } <= tables
    with db.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO audit_log (action, entity, entity_id, detail, at) "
                "VALUES ('view', 'case', 'C-1', '', CURRENT_TIMESTAMP)"
            )
        )
    with pytest.raises(DBAPIError, match="append-only"), db.begin() as conn:
        conn.execute(text("UPDATE audit_log SET detail = 'x'"))
    command.downgrade(cfg, "base")
    assert {"app_user", "audit_log", "patient", "exam_case", "case_image", "review"}.isdisjoint(
        inspect(db).get_table_names()
    )


def test_truncate_is_rejected_on_postgres(db: Engine) -> None:
    if db.dialect.name != "postgresql":
        pytest.skip("TRUNCATE exists only on PostgreSQL")
    with pytest.raises(DBAPIError, match="append-only"), db.begin() as conn:
        conn.execute(text("TRUNCATE audit_log"))
