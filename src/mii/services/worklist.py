"""Worklist data (FR-12 to FR-14): analysed cases with the probability of the breast that set the case tier."""

from __future__ import annotations

from sqlmodel import Session, col, select

from mii.db.models import BreastResult, ExamCase, Patient
from mii.domain.analysis import case_tier
from mii.domain.cases import Status
from mii.domain.triage import Tier
from mii.domain.worklist import Row

ON_LIST = (Status.COMPLETED.value, Status.REVIEWED.value)
IN_PROGRESS = (Status.QUEUED.value, Status.ANALYSING.value)


def rows(session: Session) -> list[Row]:
    """Three queries regardless of list length (NFR-02: 500 open cases in under 2 s)."""
    cases = list(session.exec(select(ExamCase).where(col(ExamCase.status).in_(ON_LIST))))
    ids = [c.case_id for c in cases]
    results: dict[object, list[BreastResult]] = {}
    for r in session.exec(select(BreastResult).where(col(BreastResult.case_id).in_(ids))) if ids else []:
        results.setdefault(r.case_id, []).append(r)
    patient_ids = [c.patient_id for c in cases]
    patients: list[Patient] = (
        list(session.exec(select(Patient).where(col(Patient.patient_id).in_(patient_ids)))) if cases else []
    )
    codes = {p.patient_id: p.pseudonym_code for p in patients}
    out = []
    for c in cases:
        breast = results.get(c.case_id, [])
        if not breast:
            continue
        tier = case_tier(r.tier for r in breast) or Tier.LOW
        p = max(r.probability_cal for r in breast if Tier(r.tier) is tier)
        out.append(Row(str(c.case_id), c.case_code, codes.get(c.patient_id, ""), tier, p, c.exam_date,
                       c.updated_at.date(), c.status == Status.REVIEWED.value))  # fmt: skip
    return out


def in_progress_count(session: Session) -> int:
    return len(list(session.exec(select(ExamCase.case_id).where(col(ExamCase.status).in_(IN_PROGRESS)))))


def unread_high(session: Session) -> int:
    """FR-14: the badge counts High cases that are analysed and not yet read."""
    return sum(1 for r in rows(session) if r.tier is Tier.HIGH and not r.reviewed)
