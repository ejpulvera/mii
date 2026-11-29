"""Accept or override a case's tier (FR-17). Each case has one review; it is audited."""

from __future__ import annotations

import uuid

from sqlmodel import Session, select

from mii.db.models import ExamCase, Review, utcnow
from mii.domain.audit import Action
from mii.domain.cases import Status
from mii.domain.review import Decision, check_accept, check_override
from mii.domain.triage import Tier
from mii.services import audit
from mii.services.analysis import results


class ReviewError(ValueError):
    """The review can't be saved; the message says what to fix."""


def get_review(session: Session, case_id: uuid.UUID) -> Review | None:
    return session.exec(select(Review).where(Review.case_id == case_id)).first()


def _ready(session: Session, case: ExamCase) -> str:
    if case.status == Status.REVIEWED.value:
        raise ReviewError("This case has already been reviewed.")
    if case.status != Status.COMPLETED.value or not case.priority_tier:
        raise ReviewError("This case has no analysis result to review yet.")
    versions = {r.model_version_id for r in results(session, case.case_id)}
    return ", ".join(sorted(versions))


def _save(session: Session, case: ExamCase, review: Review, by: uuid.UUID, detail: str) -> Review:
    session.add(review)
    case.status = Status.REVIEWED.value
    case.updated_at = utcnow()
    session.add(case)
    session.flush()
    audit.record(session, Action.REVIEW, user_id=by, entity="case", entity_id=case.case_code, detail=detail)
    return review


def accept(session: Session, case: ExamCase, *, by: uuid.UUID, birads: str | None) -> Review:
    """Keeps the model's tier and records the reader's BI-RADS category (required, so every review has one)."""
    version = _ready(session, case)
    if problems := check_accept(birads):
        raise ReviewError(" ".join(problems))
    tier = Tier(case.priority_tier or "")
    review = Review(
        case_id=case.case_id,
        reviewer_id=by,
        decision=Decision.ACCEPT.value,
        model_tier=tier.value,
        reader_tier=tier.value,
        birads=birads,
        model_version_id=version,
    )
    return _save(session, case, review, by, f"accepted {tier.value} · BI-RADS {birads}")


def override(
    session: Session,
    case: ExamCase,
    *,
    by: uuid.UUID,
    reader_tier: str | None,
    birads: str | None,
    reason: str,
    confirmed: bool = False,
) -> Review:
    version = _ready(session, case)
    model_tier = Tier(case.priority_tier or "")
    check = check_override(model_tier, reader_tier, birads, reason)
    if not check.ok:
        raise ReviewError(" ".join(check.problems))
    if check.needs_confirmation and not confirmed:
        raise ReviewError("Lowering a High case to Low needs confirmation.")
    tier = Tier(reader_tier or "")
    review = Review(
        case_id=case.case_id,
        reviewer_id=by,
        decision=Decision.OVERRIDE.value,
        model_tier=model_tier.value,
        reader_tier=tier.value,
        birads=birads,
        override_reason=reason.strip(),
        model_version_id=version,
    )
    return _save(session, case, review, by, f"override {model_tier.value} -> {tier.value}, BI-RADS {birads}")
