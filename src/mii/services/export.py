"""CSV exports. FR-21: results and reviews for performance monitoring, de-identified (case hashes, no codes).
FR-20: the audit log for a date range (administrators only)."""

from __future__ import annotations

import csv
import hashlib
import hmac
import io
from datetime import date, datetime, timedelta

from sqlmodel import Session, col, select

from mii.db.models import AuditLog, BreastResult, ExamCase, Review, User

RESULT_COLUMNS = [
    "case_hash", "exam_month", "breast", "n_views", "model_version", "probability_uncalibrated",
    "probability_calibrated", "breast_tier", "case_tier", "decision", "reader_tier", "birads", "agreement",
    "analysed_on", "reviewed_on",
]  # fmt: skip


def case_hash(case_id: object, key: bytes) -> str:
    """Keyed hash: stable across exports (rows of one case can be grouped) but not reversible to the case."""
    return hmac.new(hashlib.sha256(b"mii-export|" + key).digest(), str(case_id).encode(), "sha256").hexdigest()[:16]


def results_csv(session: Session, key: bytes) -> str:
    """No patient codes, case codes, names, free-text reasons or exact exam dates (month only)."""
    reviews = {r.case_id: r for r in session.exec(select(Review))}
    cases = {c.case_id: c for c in session.exec(select(ExamCase))}
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(RESULT_COLUMNS)
    for r in session.exec(select(BreastResult).order_by(col(BreastResult.created_at))):
        case = cases.get(r.case_id)
        rv = reviews.get(r.case_id)
        w.writerow([
            case_hash(r.case_id, key), case.exam_date.strftime("%Y-%m") if case else "", r.laterality, r.n_views,
            r.model_version_id, f"{r.probability_raw:.4f}", f"{r.probability_cal:.4f}", r.tier,
            case.priority_tier if case else "", rv.decision if rv else "", rv.reader_tier if rv else "",
            rv.birads or "" if rv else "", ("agreed" if rv.model_tier == rv.reader_tier else "override") if rv else "",
            r.created_at.date().isoformat(), rv.created_at.date().isoformat() if rv else "",
        ])  # fmt: skip
    return out.getvalue()


def audit_csv(session: Session, since: date, until: date) -> str:
    emails = {u.user_id: u.email for u in session.exec(select(User))}
    start = datetime.combine(since, datetime.min.time())
    end = datetime.combine(until + timedelta(days=1), datetime.min.time())
    rows = session.exec(
        select(AuditLog).where(col(AuditLog.at) >= start, col(AuditLog.at) < end).order_by(col(AuditLog.event_id))
    )
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["event_id", "at", "user", "action", "entity", "entity_id", "detail"])
    for a in rows:
        w.writerow([a.event_id, a.at.isoformat(), emails.get(a.user_id, "") if a.user_id else "", a.action, a.entity,
                    a.entity_id, a.detail])  # fmt: skip
    return out.getvalue()
