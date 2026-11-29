"""Sprint 4: review (FR-17), read-then-reveal setting, feature count per breast result (FR-16).

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("app_user") as batch:
        batch.add_column(sa.Column("read_then_reveal", sa.Boolean(), nullable=False, server_default=sa.false()))
    with op.batch_alter_table("breast_result") as batch:
        batch.add_column(sa.Column("n_features", sa.Integer(), nullable=True))
    op.create_table(
        "review",
        sa.Column("review_id", sa.Uuid(), primary_key=True),
        sa.Column("case_id", sa.Uuid(), sa.ForeignKey("exam_case.case_id"), nullable=False),
        sa.Column("reviewer_id", sa.Uuid(), sa.ForeignKey("app_user.user_id"), nullable=False),
        sa.Column("decision", sa.String(10), nullable=False),
        sa.Column("model_tier", sa.String(16), nullable=False),
        sa.Column("reader_tier", sa.String(16), nullable=False),
        sa.Column("birads", sa.String(3), nullable=True),
        sa.Column("override_reason", sa.String(1000), nullable=False),
        sa.Column("model_version_id", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_review_case_id", "review", ["case_id"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_review_case_id", table_name="review")
    op.drop_table("review")
    with op.batch_alter_table("breast_result") as batch:
        batch.drop_column("n_features")
    with op.batch_alter_table("app_user") as batch:
        batch.drop_column("read_then_reveal")
