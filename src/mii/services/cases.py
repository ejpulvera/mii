"""Case registration and image intake (FR-04, FR-05, FR-06)."""

from __future__ import annotations

import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import date

from sqlmodel import Session, col, select

from mii.db.models import CaseImage, ExamCase, Patient, utcnow
from mii.domain.audit import Action
from mii.domain.cases import DENSITIES, EDITABLE, Status
from mii.domain.images import (
    FileKind,
    IntakeError,
    Laterality,
    QualityResult,
    Readiness,
    SlotImage,
    View,
    check_upload,
    quality_check,
    readiness,
    slot_label,
    sniff,
)
from mii.domain.validators import ValidationError, validate_birth_year, validate_facility, validate_patient_code
from mii.services import audit, imaging
from mii.services.storage import ImageStore

CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O or 1/I, so codes read aloud clearly


class CaseError(ValueError):
    """Raised with a message that says what to fix."""


def _new_case_code(session: Session) -> str:
    while True:
        code = "C-" + "".join(secrets.choice(CODE_ALPHABET) for _ in range(6))
        if session.exec(select(ExamCase).where(ExamCase.case_code == code)).first() is None:
            return code


def register_case(
    session: Session,
    *,
    patient_code: str,
    birth_year: int,
    exam_date: date,
    facility: str,
    density: str | None,
    by: uuid.UUID,
    today: date | None = None,
) -> ExamCase:
    today = today or date.today()
    try:
        code = validate_patient_code(patient_code)
        if exam_date > today:
            raise ValidationError("The exam date can't be in the future.")
        if exam_date.year < 1990:
            raise ValidationError("Check the exam date: it is before 1990.")
        year = validate_birth_year(birth_year, exam_date.year)
        site = validate_facility(facility)
    except ValidationError as exc:
        raise CaseError(str(exc)) from exc
    if density is not None and density not in DENSITIES:
        raise CaseError("Breast density must be A, B, C, D or unknown.")

    patient = session.exec(select(Patient).where(Patient.pseudonym_code == code)).first()
    if patient is None:
        patient = Patient(pseudonym_code=code, birth_year=year)
        session.add(patient)
        session.flush()
        audit.record(session, Action.CREATE, user_id=by, entity="patient", entity_id=str(patient.patient_id))
    elif patient.birth_year != year:
        raise CaseError(f"{code} is already registered with a different birth year. Check the code and the year.")

    case = ExamCase(
        case_code=_new_case_code(session),
        patient_id=patient.patient_id,
        created_by=by,
        exam_date=exam_date,
        facility=site,
        density=density,
    )
    session.add(case)
    session.flush()
    audit.record(session, Action.CREATE, user_id=by, entity="case", entity_id=case.case_code)
    return case


def get_case(session: Session, case_id: str | uuid.UUID) -> ExamCase | None:
    try:
        return session.get(ExamCase, uuid.UUID(str(case_id)))
    except ValueError:
        return None


def case_images(session: Session, case_id: uuid.UUID) -> list[CaseImage]:
    return list(session.exec(select(CaseImage).where(CaseImage.case_id == case_id)))


def recent_cases(session: Session, by: uuid.UUID, limit: int = 20) -> list[ExamCase]:
    q = select(ExamCase).where(ExamCase.created_by == by).order_by(col(ExamCase.created_at).desc()).limit(limit)
    return list(session.exec(q))


def case_readiness(session: Session, case: ExamCase) -> Readiness:
    return readiness(
        SlotImage(Laterality(i.laterality), View(i.view), i.check_passed) for i in case_images(session, case.case_id)
    )


def _refresh_status(session: Session, case: ExamCase) -> None:
    if Status(case.status) in EDITABLE:
        case.status = (Status.READY if case_readiness(session, case).ready else Status.DRAFT).value
    case.updated_at = utcnow()
    session.add(case)


@dataclass(frozen=True)
class UploadResult:
    image: CaseImage
    quality: QualityResult


def add_image(
    session: Session,
    store: ImageStore,
    case: ExamCase,
    data: bytes,
    laterality: Laterality,
    view: View,
    *,
    by: uuid.UUID,
) -> UploadResult:
    """Validate, de-identify, encrypt and store one view; replaces whatever was in that slot."""
    if Status(case.status) not in EDITABLE:
        raise IntakeError("This case is already being analysed; its images can't be changed.")
    kind = check_upload(len(data), sniff(data))
    probe = imaging.probe(data, kind)
    stored = imaging.deidentify_dicom(data) if kind is FileKind.DICOM and probe.readable else data
    quality = quality_check(probe, laterality, view)
    sha = hashlib.sha256(stored).hexdigest()
    twin = session.exec(select(CaseImage).where(CaseImage.case_id == case.case_id, CaseImage.sha256 == sha)).first()
    if twin is not None and (twin.laterality, twin.view) != (laterality.value, view.value):
        same = slot_label(twin.laterality, twin.view)
        quality = QualityResult(
            False,
            (f"This file is the same as the {same} image. Upload the {view.value} view of the "
             f"{'right' if laterality is Laterality.RIGHT else 'left'} breast.",) + quality.problems,
        )  # fmt: skip

    old = session.exec(
        select(CaseImage).where(
            CaseImage.case_id == case.case_id, CaseImage.laterality == laterality.value, CaseImage.view == view.value
        )
    ).first()
    if old is not None:
        store.delete(old.blob_uri)
        session.delete(old)
        session.flush()

    image_id = uuid.uuid4()
    uri = store.put(f"{case.case_id}/{image_id}.{kind.value}", stored)
    image = CaseImage(
        image_id=image_id, case_id=case.case_id, laterality=laterality.value, view=view.value, file_kind=kind.value,
        blob_uri=uri, sha256=sha, size_bytes=len(stored), width=probe.width,
        height=probe.height, check_passed=quality.passed, check_message=quality.message[:500], uploaded_by=by,
    )  # fmt: skip
    session.add(image)
    session.flush()
    verb = "replaced" if old else "added"
    action_detail = f"{slot_label(laterality, view)} {verb}; check {'passed' if quality.passed else 'failed'}"
    audit.record(session, Action.CREATE, user_id=by, entity="image", entity_id=case.case_code, detail=action_detail)
    _refresh_status(session, case)
    return UploadResult(image, quality)


def remove_image(
    session: Session, store: ImageStore, case: ExamCase, laterality: Laterality, view: View, *, by: uuid.UUID
) -> None:
    if Status(case.status) not in EDITABLE:
        raise IntakeError("This case is already being analysed; its images can't be changed.")
    image = session.exec(
        select(CaseImage).where(
            CaseImage.case_id == case.case_id, CaseImage.laterality == laterality.value, CaseImage.view == view.value
        )
    ).first()
    if image is None:
        return
    store.delete(image.blob_uri)
    session.delete(image)
    session.flush()
    audit.record(
        session,
        Action.DELETE,
        user_id=by,
        entity="image",
        entity_id=case.case_code,
        detail=f"{slot_label(laterality, view)} removed",
    )
    _refresh_status(session, case)
