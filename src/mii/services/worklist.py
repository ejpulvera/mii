"""Worklist data (FR-12 to FR-14): analysed cases with the probability of the breast that set the case tier."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select as sa_select
from sqlmodel import Session, col, func, select

from mii.db.models import BreastResult, ExamCase, Patient
from mii.domain.analysis import case_tier
from mii.domain.cases import Status
from mii.domain.triage import Tier
from mii.domain.worklist import Row

ON_LIST = (Status.COMPLETED.value, Status.REVIEWED.value)
IN_PROGRESS = (Status.QUEUED.value, Status.ANALYSING.value)


def rows(session: Session, *, include_reviewed: bool = True) -> list[Row]:
    """One query over plain columns, no ORM objects (TC-27: 500 open cases, 20 users, p95 under 2 s).

    include_reviewed=False reads only cases awaiting a read, so the list doesn't grow with every finished case.
    """
    statuses = ON_LIST if include_reviewed else (Status.COMPLETED.value,)
    query = (
        sa_select(
            col(ExamCase.case_id),
            col(ExamCase.case_code),
            col(ExamCase.exam_date),
            col(ExamCase.updated_at),
            col(ExamCase.status),
            col(Patient.pseudonym_code),
            col(BreastResult.tier),
            col(BreastResult.probability_cal),
        )
        .join(Patient, col(Patient.patient_id) == col(ExamCase.patient_id))
        .join(BreastResult, col(BreastResult.case_id) == col(ExamCase.case_id))
        .where(col(ExamCase.status).in_(statuses))
    )
    cases: dict[object, tuple[Any, ...]] = {}
    breasts: dict[object, list[tuple[str, float]]] = {}
    for case_id, code, exam, updated, status, patient, tier, p in session.execute(query):
        cases.setdefault(case_id, (code, exam, updated, status, patient))
        breasts.setdefault(case_id, []).append((tier, p))
    out = []
    for case_id, (code, exam, updated, status, patient) in cases.items():
        found = breasts[case_id]
        tier = case_tier(t for t, _ in found) or Tier.LOW
        p = max(prob for t, prob in found if Tier(t) is tier)
        out.append(Row(str(case_id), code, patient or "", tier, p, exam, updated.date(),
                       status == Status.REVIEWED.value))  # fmt: skip
    return out


def in_progress_count(session: Session) -> int:
    return int(
        session.exec(select(func.count()).select_from(ExamCase).where(col(ExamCase.status).in_(IN_PROGRESS))).one()
    )


def unread_counts(session: Session) -> dict[Tier, int]:
    """Cases awaiting a read, per case tier (the worklist's stat cards)."""
    query = (
        select(ExamCase.priority_tier, func.count())
        .where(col(ExamCase.status) == Status.COMPLETED.value)
        .group_by(col(ExamCase.priority_tier))
    )
    return {Tier(t): int(n) for t, n in session.exec(query) if t}


def unread_high(session: Session) -> int:
    """FR-14: the badge counts High cases that are analysed and not yet read (a case is High when a breast is).

    Runs on every page for radiologists, so it is a single COUNT.
    """
    query = (
        select(func.count(func.distinct(BreastResult.case_id)))
        .join(ExamCase, col(ExamCase.case_id) == col(BreastResult.case_id))
        .where(col(ExamCase.status) == Status.COMPLETED.value, col(BreastResult.tier) == Tier.HIGH.value)
    )
    return int(session.exec(query).one())
