"""TC-30 (NFR-08): the restore drill's checks (`mii.cli verify-db`) pass on a healthy, migrated database and
catch a database that is behind, incomplete, or has lost its append-only audit triggers."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, text
from sqlmodel import SQLModel

from mii.cli import main as cli
from mii.db import append_only
from mii.db.session import session_scope
from mii.domain.audit import Action
from mii.services import audit, ops

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def migrate(db: Engine, monkeypatch: pytest.MonkeyPatch) -> Iterator[Config]:
    """An empty database brought up with Alembic, as production is; put back to empty afterwards."""
    SQLModel.metadata.drop_all(db)
    monkeypatch.setenv("MII_DATABASE_URL", db.url.render_as_string(hide_password=False))
    cfg = Config(str(ROOT / "alembic.ini"))
    yield cfg
    command.downgrade(cfg, "base")
    with db.begin() as conn:
        conn.execute(text("DROP TABLE IF EXISTS alembic_version"))


def test_a_migrated_database_passes(migrate: Config, capsys: pytest.CaptureFixture[str]) -> None:
    command.upgrade(migrate, "head")
    with session_scope() as s:
        audit.record(s, Action.SIGN_OUT, entity="session")
    assert cli(["verify-db"]) == 0
    out = capsys.readouterr().out
    assert f"ok    migration: at {ops.head_revision()}" in out
    assert "ok    audit append-only: an update was refused" in out
    assert "audit_log 1" in out


def test_a_database_behind_the_latest_migration_fails(migrate: Config, db: Engine) -> None:
    command.upgrade(migrate, "0004")
    checks = {c.name: c for c in ops.verify(db)}
    assert not checks["tables"].ok  # threshold_change and report arrive in 0005


def test_missing_audit_triggers_are_reported(migrate: Config, db: Engine) -> None:
    command.upgrade(migrate, "head")
    with session_scope() as s:
        audit.record(s, Action.SIGN_OUT, entity="session")
    with db.begin() as conn:
        if conn.dialect.name == "postgresql":
            append_only.uninstall(conn)
        else:
            conn.execute(text("DROP TRIGGER audit_log_no_update"))
    checks = {c.name: c for c in ops.verify(db)}
    assert not checks["audit append-only"].ok
    with db.begin() as conn:
        append_only.install(conn)
