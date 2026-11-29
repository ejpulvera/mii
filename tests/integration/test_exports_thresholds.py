"""Audit-log export (FR-20) and threshold rejection (FR-23)."""

from __future__ import annotations

import csv
import io
import uuid
from collections.abc import Callable
from datetime import date, timedelta

import pytest

from mii.db.session import session_scope
from mii.domain.access import Role
from mii.domain.thresholds import ThresholdError
from mii.services import export, models_registry, thresholds
from mii.services.auth import create_user


def test_audit_export_has_every_event_in_range(analysed: Callable[..., str]) -> None:
    analysed("PT-2026-0901", right=0.9)
    with session_scope() as s:
        today = date.today()
        rows = list(csv.DictReader(io.StringIO(export.audit_csv(s, today - timedelta(days=1), today))))
        assert {"create", "analysis"} <= {r["action"] for r in rows}
        assert export.audit_csv(s, today - timedelta(days=30), today - timedelta(days=10)).count("\n") == 1


def test_rejected_change_leaves_thresholds_alone(analysed: Callable[..., str]) -> None:
    analysed("PT-2026-0902", right=0.9)
    with session_scope() as s:
        a = create_user(
            s, email="a@clinic.example", full_name="A", role=Role.ADMINISTRATOR, password="a long password!"
        )
        b = create_user(
            s, email="b@clinic.example", full_name="B", role=Role.ADMINISTRATOR, password="a long password!"
        )
        change = thresholds.propose(s, t_low=0.1, t_high=0.4, reason="Local calibration study.", by=a.user_id)
        with pytest.raises(ThresholdError, match="waiting for approval"):
            thresholds.propose(s, t_low=0.12, t_high=0.4, reason="Local calibration study.", by=a.user_id)
        thresholds.decide(s, change.change_id, approve=False, by=b.user_id)
        mv = models_registry.active(s)
        assert mv is not None and (mv.t_low, mv.t_high) == (0.165, 0.504)
        assert [c.status for c in thresholds.history(s)] == ["rejected"]
        with pytest.raises(ThresholdError, match="No such proposal"):
            thresholds.decide(s, uuid.uuid4(), approve=True, by=b.user_id)
