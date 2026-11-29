"""Sprint 5: report (FR-18), threshold_change (FR-23), bundle thresholds on model_version.

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("model_version") as batch:
        batch.add_column(sa.Column("bundle_t_low", sa.Float(), nullable=True))
        batch.add_column(sa.Column("bundle_t_high", sa.Float(), nullable=True))
    op.execute("UPDATE model_version SET bundle_t_low = t_low, bundle_t_high = t_high")
    op.create_table(
        "report",
        sa.Column("report_id", sa.Uuid(), primary_key=True),
        sa.Column("case_id", sa.Uuid(), sa.ForeignKey("exam_case.case_id"), nullable=False),
        sa.Column("signed_by", sa.Uuid(), sa.ForeignKey("app_user.user_id"), nullable=False),
        sa.Column("blob_uri", sa.String(300), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("impression", sa.String(2000), nullable=False),
        sa.Column("signed_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_report_case_id", "report", ["case_id"])
    op.create_table(
        "threshold_change",
        sa.Column("change_id", sa.Uuid(), primary_key=True),
        sa.Column("model_version_id", sa.String(64), sa.ForeignKey("model_version.model_version_id"), nullable=False),
        sa.Column("old_t_low", sa.Float(), nullable=False),
        sa.Column("old_t_high", sa.Float(), nullable=False),
        sa.Column("t_low", sa.Float(), nullable=False),
        sa.Column("t_high", sa.Float(), nullable=False),
        sa.Column("reason", sa.String(1000), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("proposed_by", sa.Uuid(), sa.ForeignKey("app_user.user_id"), nullable=False),
        sa.Column("proposed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decided_by", sa.Uuid(), sa.ForeignKey("app_user.user_id"), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_threshold_change_status", "threshold_change", ["status"])


def downgrade() -> None:
    op.drop_index("ix_threshold_change_status", table_name="threshold_change")
    op.drop_table("threshold_change")
    op.drop_index("ix_report_case_id", table_name="report")
    op.drop_table("report")
    with op.batch_alter_table("model_version") as batch:
        batch.drop_column("bundle_t_high")
        batch.drop_column("bundle_t_low")
