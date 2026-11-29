"""Shared fixtures. `db` gives each test an empty database with the Sprint 1 schema and the append-only triggers.

It always runs on SQLite. It also runs on PostgreSQL when one is available: in CI (MII_ENVIRONMENT=ci with a
postgresql:// MII_DATABASE_URL) or locally when MII_TEST_POSTGRES_URL is set.
"""

from __future__ import annotations

import os
from collections.abc import Iterator

import pytest
from sqlalchemy import Engine
from sqlmodel import SQLModel

from mii.db import session as dbs


def postgres_url() -> str | None:
    url = os.environ.get("MII_TEST_POSTGRES_URL", "")
    if not url and os.environ.get("MII_ENVIRONMENT") == "ci":
        url = os.environ.get("MII_DATABASE_URL", "")
    return url if url.startswith("postgresql") else None


BACKENDS = ["sqlite"] + (["postgresql"] if postgres_url() else [])


@pytest.fixture(params=BACKENDS)
def db(request: pytest.FixtureRequest, tmp_path: os.PathLike[str]) -> Iterator[Engine]:
    url = f"sqlite:///{tmp_path}/mii.db" if request.param == "sqlite" else postgres_url()
    engine = dbs.configure(url)
    SQLModel.metadata.drop_all(engine)
    dbs.create_all()
    yield engine
    SQLModel.metadata.drop_all(engine)
    engine.dispose()


# NiceGUI's simulated browser (the `user` fixture) for the UI tests in tests/ui.
pytest_plugins = ["nicegui.testing.user_plugin"]
