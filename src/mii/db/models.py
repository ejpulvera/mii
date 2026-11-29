"""SQLModel tables (SRS ERD). Change a table only together with a new Alembic migration.

Sprint 1: user, audit_log. Sprint 2: patient, case, image. Sprint 3: model_version, breast_result.
Sprint 4: review; user read-then-reveal setting; feature count per result.
Sprint 5: report, threshold_change; bundle thresholds kept on model_version.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import JSON, BigInteger, Column, DateTime, Integer, UniqueConstraint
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
    read_then_reveal: bool = False  # style guide rule 4: hide the result until the reader has looked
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


class Patient(SQLModel, table=True):
    """Pseudonymised only (NFR-04): a code and a birth year, never a name, ID number or date of birth."""

    __tablename__ = "patient"

    patient_id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    pseudonym_code: str = Field(max_length=16, unique=True, index=True)  # PT-YYYY-NNNN
    birth_year: int
    created_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime(timezone=True), nullable=False))


class ExamCase(SQLModel, table=True):
    """One screening exam. Stored as exam_case because CASE is a reserved word in SQL."""

    __tablename__ = "exam_case"

    case_id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    case_code: str = Field(max_length=16, unique=True, index=True)  # C-XXXXXX, shown on screens
    patient_id: uuid.UUID = Field(foreign_key="patient.patient_id", index=True)
    created_by: uuid.UUID = Field(foreign_key="app_user.user_id")
    exam_date: date
    facility: str = Field(max_length=120)
    density: str | None = Field(default=None, max_length=8)  # BI-RADS A-D, or None if unknown
    status: str = Field(default="draft", max_length=16, index=True)  # mii.domain.cases.Status
    priority_tier: str | None = Field(default=None, max_length=16)  # higher of the breast tiers (FR-10)
    analysis_attempts: int = 0
    analysis_error: str = Field(default="", max_length=500)
    created_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime(timezone=True), nullable=False))
    updated_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime(timezone=True), nullable=False))


class CaseImage(SQLModel, table=True):
    """One uploaded view. The file itself is encrypted in Blob storage; the original file name is not kept."""

    __tablename__ = "case_image"
    __table_args__ = (UniqueConstraint("case_id", "laterality", "view", name="uq_case_image_slot"),)

    image_id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    case_id: uuid.UUID = Field(foreign_key="exam_case.case_id", index=True)
    laterality: str = Field(max_length=1)  # R | L
    view: str = Field(max_length=3)  # CC | MLO
    file_kind: str = Field(max_length=8)  # dicom | png | jpeg
    blob_uri: str = Field(max_length=300)
    sha256: str = Field(max_length=64)  # of the stored (de-identified, unencrypted) file
    size_bytes: int
    width: int
    height: int
    check_passed: bool
    check_message: str = Field(default="", max_length=500)
    uploaded_by: uuid.UUID = Field(foreign_key="app_user.user_id")
    uploaded_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime(timezone=True), nullable=False))


class ModelVersion(SQLModel, table=True):
    """A model bundle that passed validation (FR-24). Exactly one is active; analysis uses only that one."""

    __tablename__ = "model_version"

    model_version_id: str = Field(primary_key=True, max_length=64)  # e.g. mii-cbis-3.0
    bundle_sha256: str = Field(max_length=64)
    platt_a: float | None = None
    platt_b: float | None = None
    t_low: float  # thresholds in use (FR-23 changes them after a second administrator approves)
    t_high: float
    bundle_t_low: float | None = None  # as shipped in the bundle, for reference and audit
    bundle_t_high: float | None = None
    metrics_json: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    validated_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime(timezone=True), nullable=False))
    deployed_at: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True), nullable=True))
    is_active: bool = False


class BreastResult(SQLModel, table=True):
    """One breast's analysis (FR-09 to FR-11). Heat-maps are encrypted PNGs in Blob storage, listed in heatmaps_json."""

    __tablename__ = "breast_result"
    __table_args__ = (UniqueConstraint("case_id", "laterality", name="uq_breast_result_case_side"),)

    result_id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    case_id: uuid.UUID = Field(foreign_key="exam_case.case_id", index=True)
    laterality: str = Field(max_length=1)
    model_version_id: str = Field(foreign_key="model_version.model_version_id", max_length=64)
    n_views: int
    probability_raw: float  # before calibration, kept for audit (FR-10)
    probability_cal: float
    tier: str = Field(max_length=16)
    contributions_json: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    heatmaps_json: list[dict[str, Any]] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    latency_s: float | None = None
    n_features: int | None = None  # BWM-MCDM-selected features the classifier used (FR-16)
    created_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime(timezone=True), nullable=False))


class Review(SQLModel, table=True):
    """The radiologist's decision on a case (FR-17). The model's tier is copied so agreement can be measured."""

    __tablename__ = "review"

    review_id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    case_id: uuid.UUID = Field(foreign_key="exam_case.case_id", unique=True, index=True)
    reviewer_id: uuid.UUID = Field(foreign_key="app_user.user_id")
    decision: str = Field(max_length=10)  # accept | override
    model_tier: str = Field(max_length=16)
    reader_tier: str = Field(max_length=16)
    birads: str | None = Field(default=None, max_length=3)
    override_reason: str = Field(default="", max_length=1000)
    model_version_id: str = Field(max_length=64)
    created_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime(timezone=True), nullable=False))


class Report(SQLModel, table=True):
    """A signed PDF report (FR-18), stored encrypted like the images."""

    __tablename__ = "report"

    report_id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    case_id: uuid.UUID = Field(foreign_key="exam_case.case_id", index=True)
    signed_by: uuid.UUID = Field(foreign_key="app_user.user_id")
    blob_uri: str = Field(max_length=300)
    sha256: str = Field(max_length=64)
    impression: str = Field(default="", max_length=2000)
    signed_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime(timezone=True), nullable=False))


class ThresholdChange(SQLModel, table=True):
    """A proposed change to t_low / t_high (FR-23); inactive until a different administrator approves it."""

    __tablename__ = "threshold_change"

    change_id: uuid.UUID = Field(default_factory=uuid.uuid4, primary_key=True)
    model_version_id: str = Field(foreign_key="model_version.model_version_id", max_length=64)
    old_t_low: float
    old_t_high: float
    t_low: float
    t_high: float
    reason: str = Field(max_length=1000)
    status: str = Field(default="pending", max_length=10, index=True)
    proposed_by: uuid.UUID = Field(foreign_key="app_user.user_id")
    proposed_at: datetime = Field(default_factory=utcnow, sa_column=Column(DateTime(timezone=True), nullable=False))
    decided_by: uuid.UUID | None = Field(default=None, foreign_key="app_user.user_id")
    decided_at: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True), nullable=True))
