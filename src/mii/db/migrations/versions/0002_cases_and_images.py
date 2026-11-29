"""Sprint 2: patient, exam_case and case_image (FR-04 to FR-06).

Revision ID: 0002
Revises: 0001
Create Date: 2026-11-29
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "patient",
        sa.Column("patient_id", sa.Uuid(), primary_key=True),
        sa.Column("pseudonym_code", sa.String(16), nullable=False),
        sa.Column("birth_year", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_patient_pseudonym_code", "patient", ["pseudonym_code"], unique=True)
    op.create_table(
        "exam_case",
        sa.Column("case_id", sa.Uuid(), primary_key=True),
        sa.Column("case_code", sa.String(16), nullable=False),
        sa.Column("patient_id", sa.Uuid(), sa.ForeignKey("patient.patient_id"), nullable=False),
        sa.Column("created_by", sa.Uuid(), sa.ForeignKey("app_user.user_id"), nullable=False),
        sa.Column("exam_date", sa.Date(), nullable=False),
        sa.Column("facility", sa.String(120), nullable=False),
        sa.Column("density", sa.String(8), nullable=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("priority_tier", sa.String(16), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_exam_case_case_code", "exam_case", ["case_code"], unique=True)
    op.create_index("ix_exam_case_patient_id", "exam_case", ["patient_id"])
    op.create_index("ix_exam_case_status", "exam_case", ["status"])
    op.create_table(
        "case_image",
        sa.Column("image_id", sa.Uuid(), primary_key=True),
        sa.Column("case_id", sa.Uuid(), sa.ForeignKey("exam_case.case_id"), nullable=False),
        sa.Column("laterality", sa.String(1), nullable=False),
        sa.Column("view", sa.String(3), nullable=False),
        sa.Column("file_kind", sa.String(8), nullable=False),
        sa.Column("blob_uri", sa.String(300), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        sa.Column("check_passed", sa.Boolean(), nullable=False),
        sa.Column("check_message", sa.String(500), nullable=False),
        sa.Column("uploaded_by", sa.Uuid(), sa.ForeignKey("app_user.user_id"), nullable=False),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("case_id", "laterality", "view", name="uq_case_image_slot"),
    )
    op.create_index("ix_case_image_case_id", "case_image", ["case_id"])


def downgrade() -> None:
    op.drop_table("case_image")
    op.drop_index("ix_exam_case_status", table_name="exam_case")
    op.drop_index("ix_exam_case_patient_id", table_name="exam_case")
    op.drop_index("ix_exam_case_case_code", table_name="exam_case")
    op.drop_table("exam_case")
    op.drop_index("ix_patient_pseudonym_code", table_name="patient")
    op.drop_table("patient")
