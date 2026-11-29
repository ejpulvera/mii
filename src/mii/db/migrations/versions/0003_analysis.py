"""Sprint 3: model_version, breast_result, analysis attempts, and the Procrastinate job queue (FR-07 to FR-11, FR-24).

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


DROP_PROCRASTINATE = """
DO $$
DECLARE r record;
BEGIN
  FOR r IN SELECT tablename FROM pg_tables WHERE schemaname = current_schema() AND tablename LIKE 'procrastinate%' LOOP
    EXECUTE format('DROP TABLE IF EXISTS %I CASCADE', r.tablename);
  END LOOP;
  FOR r IN SELECT p.oid::regprocedure AS f FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
           WHERE n.nspname = current_schema() AND p.proname LIKE 'procrastinate%' LOOP
    EXECUTE 'DROP FUNCTION IF EXISTS ' || r.f::text || ' CASCADE';
  END LOOP;
  FOR r IN SELECT t.typname FROM pg_type t JOIN pg_namespace n ON n.oid = t.typnamespace
           WHERE n.nspname = current_schema() AND t.typname LIKE 'procrastinate%' AND t.typtype IN ('e', 'c') LOOP
    EXECUTE format('DROP TYPE IF EXISTS %I CASCADE', r.typname);
  END LOOP;
END $$;
"""


def upgrade() -> None:
    with op.batch_alter_table("exam_case") as batch:
        batch.add_column(sa.Column("analysis_attempts", sa.Integer(), nullable=False, server_default="0"))
        batch.add_column(sa.Column("analysis_error", sa.String(500), nullable=False, server_default=""))
    op.create_table(
        "model_version",
        sa.Column("model_version_id", sa.String(64), primary_key=True),
        sa.Column("bundle_sha256", sa.String(64), nullable=False),
        sa.Column("platt_a", sa.Float(), nullable=True),
        sa.Column("platt_b", sa.Float(), nullable=True),
        sa.Column("t_low", sa.Float(), nullable=False),
        sa.Column("t_high", sa.Float(), nullable=False),
        sa.Column("metrics_json", sa.JSON(), nullable=False),
        sa.Column("validated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deployed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
    )
    op.create_table(
        "breast_result",
        sa.Column("result_id", sa.Uuid(), primary_key=True),
        sa.Column("case_id", sa.Uuid(), sa.ForeignKey("exam_case.case_id"), nullable=False),
        sa.Column("laterality", sa.String(1), nullable=False),
        sa.Column("model_version_id", sa.String(64), sa.ForeignKey("model_version.model_version_id"), nullable=False),
        sa.Column("n_views", sa.Integer(), nullable=False),
        sa.Column("probability_raw", sa.Float(), nullable=False),
        sa.Column("probability_cal", sa.Float(), nullable=False),
        sa.Column("tier", sa.String(16), nullable=False),
        sa.Column("contributions_json", sa.JSON(), nullable=False),
        sa.Column("heatmaps_json", sa.JSON(), nullable=False),
        sa.Column("latency_s", sa.Float(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("case_id", "laterality", name="uq_breast_result_case_side"),
    )
    op.create_index("ix_breast_result_case_id", "breast_result", ["case_id"])
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":  # the job queue lives in PostgreSQL (no Redis)
        from procrastinate.schema import SchemaManager

        bind.connection.driver_connection.execute(SchemaManager.get_schema())  # raw: the SQL contains '%'


def downgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":  # remove every procrastinate_* table, function and type
        bind.connection.driver_connection.execute(DROP_PROCRASTINATE)
    op.drop_index("ix_breast_result_case_id", table_name="breast_result")
    op.drop_table("breast_result")
    op.drop_table("model_version")
    with op.batch_alter_table("exam_case") as batch:
        batch.drop_column("analysis_error")
        batch.drop_column("analysis_attempts")
