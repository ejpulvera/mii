"""Finalised cases (FR-19): search by code, case ID, date, reviewer and agreement; reader-model agreement stats."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlmodel import Session, col, func, select

from mii.db.models import ExamCase, Patient, Review, User
from mii.domain.triage import TIER_ORDER, Tier

LIMIT = 200


@dataclass(frozen=True)
class HistoryRow:
    case_id: uuid.UUID
    case_code: str
    patient_code: str
    finalised: datetime
    model_tier: str
    reader_tier: str
    reviewer: str
    agreed: bool
    birads: str | None = None  # the reader's BI-RADS category (required since accept records it too)


def search(
    session: Session,
    *,
    text: str = "",
    since: date | None = None,
    until: date | None = None,
    reviewer: uuid.UUID | None = None,
    agreement: str = "all",
    limit: int = LIMIT,
) -> list[HistoryRow]:
    """One indexed query; the database does the filtering, so 10,000 cases stay fast."""
    q = (
        select(Review, ExamCase.case_code, Patient.pseudonym_code, User.full_name)
        .join(ExamCase, col(ExamCase.case_id) == col(Review.case_id))
        .join(Patient, col(Patient.patient_id) == col(ExamCase.patient_id))
        .join(User, col(User.user_id) == col(Review.reviewer_id))
    )
    t = text.strip().upper()
    if t:
        try:
            q = q.where(col(Review.case_id) == uuid.UUID(text.strip()))
        except ValueError:
            q = q.where(col(ExamCase.case_code).contains(t) | col(Patient.pseudonym_code).contains(t))
    if since:
        q = q.where(col(Review.created_at) >= datetime.combine(since, datetime.min.time()))
    if until:
        q = q.where(col(Review.created_at) < datetime.combine(until + timedelta(days=1), datetime.min.time()))
    if reviewer:
        q = q.where(col(Review.reviewer_id) == reviewer)
    if agreement == "agreed":
        q = q.where(col(Review.model_tier) == col(Review.reader_tier))
    elif agreement == "override":
        q = q.where(col(Review.model_tier) != col(Review.reader_tier))
    q = q.order_by(col(Review.created_at).desc()).limit(limit)
    return [
        HistoryRow(
            r.case_id,
            code,
            pcode,
            r.created_at,
            r.model_tier,
            r.reader_tier,
            name,
            r.model_tier == r.reader_tier,
            r.birads,
        )  # fmt: skip
        for r, code, pcode, name in session.exec(q).all()
    ]


@dataclass(frozen=True)
class Stats:
    finalised: int
    agreement: float | None
    upgraded: int
    downgraded: int


def stats(session: Session, days: int = 30) -> Stats:
    since = datetime.now() - timedelta(days=days)
    rows = session.exec(
        select(Review.model_tier, Review.reader_tier, func.count())
        .where(col(Review.created_at) >= since).group_by(col(Review.model_tier), col(Review.reader_tier))
    ).all()  # fmt: skip
    total = sum(n for _, _, n in rows)
    agreed = sum(n for m, r, n in rows if m == r)
    up = sum(n for m, r, n in rows if TIER_ORDER[Tier(r)] < TIER_ORDER[Tier(m)])
    down = sum(n for m, r, n in rows if TIER_ORDER[Tier(r)] > TIER_ORDER[Tier(m)])
    return Stats(total, agreed / total if total else None, up, down)


def reviewers(session: Session) -> list[tuple[uuid.UUID, str]]:
    q = select(User.user_id, User.full_name).join(Review, col(Review.reviewer_id) == col(User.user_id)).distinct()
    return [(uid, name) for uid, name in session.exec(q).all()]
