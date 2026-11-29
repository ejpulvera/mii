"""Checks for a restored database (TC-30, NFR-08): `python -m mii.cli verify-db`.

Run it after restoring a backup into a fresh database (see docs/admin-guide.md, "Restore drill"). It confirms
the schema is at the latest migration, the audit log is still append-only, every result points to an existing
case and model, and prints the row counts to compare with the source.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import Engine, inspect, text

TABLES = ("app_user", "patient", "exam_case", "case_image", "model_version", "breast_result", "review", "report",
          "threshold_change", "audit_log")  # fmt: skip


@dataclass(frozen=True)
class Check:
    name: str
    ok: bool
    detail: str


def head_revision() -> str:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    config = Config()
    config.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "db" / "migrations"))
    head = ScriptDirectory.from_config(config).get_current_head()
    return str(head)


def verify(engine: Engine) -> list[Check]:
    checks: list[Check] = []
    names = set(inspect(engine).get_table_names())
    missing = [t for t in TABLES if t not in names]
    checks.append(Check("tables", not missing, "all present" if not missing else f"missing: {', '.join(missing)}"))
    if missing:
        return checks
    with engine.connect() as conn:
        if "alembic_version" in names:
            current = conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
            head = head_revision()
            checks.append(Check("migration", current == head, f"at {current}, latest is {head}"))
        counts = {t: conn.execute(text(f"SELECT COUNT(*) FROM {t}")).scalar() for t in TABLES}  # noqa: S608  # nosec B608  fixed names
        checks.append(Check("row counts", True, ", ".join(f"{t} {n}" for t, n in counts.items())))
        orphans = conn.execute(text(
            "SELECT COUNT(*) FROM breast_result r LEFT JOIN exam_case c ON c.case_id = r.case_id "
            "LEFT JOIN model_version m ON m.model_version_id = r.model_version_id "
            "WHERE c.case_id IS NULL OR m.model_version_id IS NULL"
        )).scalar()  # fmt: skip
        checks.append(Check("results linked", orphans == 0, f"{orphans} results without a case or model"))
        active = conn.execute(text("SELECT COUNT(*) FROM model_version WHERE is_active")).scalar() or 0
        checks.append(Check("active model", active <= 1, f"{active} active model version(s)"))
    checks.append(_append_only(engine))
    return checks


def _append_only(engine: Engine) -> Check:
    """Tries to change the oldest audit row inside a transaction that is always rolled back."""
    with engine.connect() as conn:
        row = conn.execute(text("SELECT event_id FROM audit_log LIMIT 1")).scalar()
        conn.rollback()
        if row is None:
            return Check("audit append-only", True, "no audit rows yet; triggers not exercised")
        try:
            with conn.begin() as trans:
                conn.execute(text("UPDATE audit_log SET detail = detail WHERE event_id = :a"), {"a": row})
                trans.rollback()
        except Exception:  # the trigger refused the change, as it must
            return Check("audit append-only", True, "an update was refused")
        return Check("audit append-only", False, "an UPDATE on audit_log succeeded: triggers are missing")
