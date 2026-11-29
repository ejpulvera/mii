"""Synthetic analysed cases for load tests and demonstrations (TC-27): `python -m mii.cli seed-demo --cases 500`.

Each case gets a pseudonymous code from the reserved PT-2099-NNNN range, two analysed breasts scored by the
active model's thresholds, and no images (the viewer shows an empty slot). Refused in production, so a live
clinic database never holds made-up results.
"""

from __future__ import annotations

import random
import uuid
from datetime import UTC, date, datetime, timedelta

from sqlmodel import Session, col, select

from mii.db.models import BreastResult, ExamCase, Patient
from mii.domain.analysis import case_tier
from mii.domain.triage import Thresholds, assign_tier
from mii.services import models_registry

DEMO_YEAR = 2099  # PT-2099-NNNN: easy to find and delete
FACILITY = "Synthetic load-test data"


class DemoError(Exception):
    pass


def seed(session: Session, n: int, *, created_by: uuid.UUID, environment: str, rng_seed: int = 7) -> int:
    """Bulk-insert n completed cases; returns how many were added (codes already used are skipped)."""
    if environment == "production":
        raise DemoError("Synthetic cases are never added to the production database.")
    if not 1 <= n <= 9999:
        raise DemoError("Choose between 1 and 9999 cases.")
    model = models_registry.active(session)
    if model is None:
        raise DemoError("Activate a validated model first (Model versions page).")
    used = set(session.exec(select(Patient.pseudonym_code).where(col(Patient.pseudonym_code).like("PT-2099-%"))))
    th = Thresholds(model.t_low, model.t_high)
    rng = random.Random(rng_seed)  # noqa: S311  made-up probabilities, nothing secret
    now = datetime.now(UTC)
    patients, cases, results = [], [], []
    for i in range(1, n + 1):
        code = f"PT-{DEMO_YEAR}-{i:04d}"
        if code in used:
            continue
        pid, cid = uuid.uuid4(), uuid.uuid4()
        breasts = {side: round(rng.betavariate(0.6, 1.4), 4) for side in "RL"}
        tiers = {side: assign_tier(p, th) for side, p in breasts.items()}
        patients.append({"patient_id": pid, "pseudonym_code": code, "birth_year": 1950 + rng.randrange(30),
                         "created_at": now})  # fmt: skip
        cases.append({"case_id": cid, "case_code": f"C-D{i:05d}", "patient_id": pid, "created_by": created_by,
                      "exam_date": date.today() - timedelta(days=rng.randrange(14)), "facility": FACILITY,
                      "density": None, "status": "completed", "priority_tier": str(case_tier(tiers.values())),
                      "analysis_attempts": 1, "analysis_error": "", "created_at": now, "updated_at": now})  # fmt: skip
        for side, p in breasts.items():
            results.append({"result_id": uuid.uuid4(), "case_id": cid, "laterality": side,
                            "model_version_id": model.model_version_id, "n_views": 2, "probability_raw": p,
                            "probability_cal": p, "tier": tiers[side].value, "contributions_json": {},
                            "heatmaps_json": [], "latency_s": None, "n_features": None,
                            "created_at": now})  # fmt: skip
    if patients:
        bind = session.connection()
        bind.execute(Patient.__table__.insert(), patients)  # type: ignore[attr-defined]
        bind.execute(ExamCase.__table__.insert(), cases)  # type: ignore[attr-defined]
        bind.execute(BreastResult.__table__.insert(), results)  # type: ignore[attr-defined]
    return len(patients)
