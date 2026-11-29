"""Database engine and sessions. The URL comes from MII_DATABASE_URL (or Heroku's DATABASE_URL)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Engine
from sqlmodel import Session, SQLModel, create_engine

from mii.db import append_only
from mii.db import models as _models  # noqa: F401  (registers the tables on SQLModel.metadata)
from mii.settings import Settings

_engine: Engine | None = None


def configure(url: str | None = None) -> Engine:
    """(Re)create the engine; tests call this with a temporary database."""
    global _engine
    if _engine is not None:
        _engine.dispose()
    url = url or Settings().database_url
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    _engine = create_engine(url, pool_pre_ping=True, connect_args=connect_args)
    return _engine


def engine() -> Engine:
    return _engine if _engine is not None else configure()


@contextmanager
def session_scope() -> Iterator[Session]:
    """One unit of work: commits on success, rolls back on any error."""
    with Session(engine(), expire_on_commit=False) as session:
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise


def create_all() -> None:
    """Quick local/test schema without Alembic. Production uses `alembic upgrade head`."""
    SQLModel.metadata.create_all(engine())
    with engine().begin() as conn:
        append_only.install(conn)
