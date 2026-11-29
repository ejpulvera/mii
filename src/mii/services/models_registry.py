"""Model versions (FR-24): a bundle is used only after it has passed validation and been activated.

The inference service serves whichever bundle its MII_MODEL_VERSION names. Analysis refuses to run unless that
bundle is the active, validated version here, so an unvalidated or tampered bundle can never score a patient.
Rollback: point the service back to the previous version (one `az containerapp update`), then re-activate it here.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlmodel import Session, col, select

from mii.db.models import ModelVersion, utcnow
from mii.domain.audit import Action
from mii.services import audit


class ModelNotActive(RuntimeError):
    """The service's bundle is not the active validated version; analysis must not run."""


def active(session: Session) -> ModelVersion | None:
    return session.exec(select(ModelVersion).where(col(ModelVersion.is_active).is_(True))).first()


def all_versions(session: Session) -> list[ModelVersion]:
    return list(session.exec(select(ModelVersion).order_by(col(ModelVersion.validated_at).desc())))


def record_validation(
    session: Session, info: dict[str, Any], report: dict[str, Any], *, by: uuid.UUID
) -> ModelVersion | None:
    """Store a passed validation and make it the active version; a failed one is only audited (and rejected)."""
    version = str(info["model_version"])
    sha = str(info["bundle_sha256"])
    detail = f"{version} max diff {report.get('max_diff')}"
    if not report.get("passed") or report.get("bundle_sha256") != sha or report.get("model_version") != version:
        audit.record(
            session,
            Action.CONFIGURATION,
            user_id=by,
            entity="model_version",
            entity_id=version,
            detail=f"validation FAILED: {detail}",
        )
        return None
    mv = session.get(ModelVersion, version)
    if mv is not None and mv.bundle_sha256 != sha:
        audit.record(
            session,
            Action.CONFIGURATION,
            user_id=by,
            entity="model_version",
            entity_id=version,
            detail="validation FAILED: same version name, different files",
        )
        return None
    cal = info.get("calibration") or {}
    th = info["thresholds"]
    if mv is None:
        mv = ModelVersion(
            model_version_id=version,
            bundle_sha256=sha,
            t_low=float(th["t_low"]),
            t_high=float(th["t_high"]),
            platt_a=cal.get("a"),
            platt_b=cal.get("b"),
        )
    mv.bundle_t_low, mv.bundle_t_high = float(th["t_low"]), float(th["t_high"])
    mv.metrics_json = {
        "golden_max_diff": report.get("max_diff"),
        "golden_cases": len(report.get("cases", [])),
        "model_card": info.get("model_card", {}),
    }
    mv.validated_at = utcnow()
    session.add(mv)
    session.flush()
    activate(session, version, by=by)
    audit.record(
        session,
        Action.CONFIGURATION,
        user_id=by,
        entity="model_version",
        entity_id=version,
        detail=f"validation passed: {detail}",
    )
    return mv


def activate(session: Session, version: str, *, by: uuid.UUID) -> ModelVersion:
    target = session.get(ModelVersion, version)
    if target is None:
        raise ValueError(f"{version} has not been validated.")
    for mv in all_versions(session):
        if mv.is_active and mv.model_version_id != version:
            mv.is_active = False
            session.add(mv)
    target.is_active = True
    target.deployed_at = utcnow()
    session.add(target)
    session.flush()
    audit.record(
        session, Action.CONFIGURATION, user_id=by, entity="model_version", entity_id=version, detail="activated"
    )
    return target


def require_active(session: Session, info: dict[str, Any]) -> ModelVersion:
    mv = active(session)
    if mv is None:
        raise ModelNotActive("No model version is active. A model developer must validate the bundle first.")
    if info.get("model_version") != mv.model_version_id or info.get("bundle_sha256") != mv.bundle_sha256:
        raise ModelNotActive(
            f"The inference service runs {info.get('model_version')}, but the active validated version is "
            f"{mv.model_version_id}. Validate the new bundle, or roll the service back."
        )
    return mv
