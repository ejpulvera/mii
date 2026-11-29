"""Run the model on a case (FR-07 to FR-11): one inference call per breast, results and heat-maps stored."""

from __future__ import annotations

import base64
import uuid
from collections import defaultdict

from sqlmodel import Session, select

from mii.db.models import BreastResult, CaseImage, ExamCase, utcnow
from mii.domain.analysis import MAX_RETRIES, case_tier, check_tier, contribution_shares
from mii.domain.audit import Action
from mii.domain.cases import Status
from mii.domain.images import Laterality, View
from mii.domain.triage import Thresholds, assign_tier
from mii.services import audit, models_registry
from mii.services.cases import case_images, case_readiness, get_case
from mii.services.inference_client import InferenceClient
from mii.services.storage import ImageStore

EXTENSION = {"dicom": ".dcm", "png": ".png", "jpeg": ".jpg"}  # the inference service reads by extension
VIEW_ORDER = {View.CC.value: 0, View.MLO.value: 1}


class AnalysisError(ValueError):
    """The case can't be analysed as it is; the message says why."""


def submit(session: Session, case: ExamCase, *, by: uuid.UUID) -> None:
    """The technologist's "Run analysis" (or "Try again" after a failure): every image must pass (FR-06, FR-07)."""
    if Status(case.status) is Status.FAILED and not case_readiness(session, case).ready:
        raise AnalysisError(" ".join(case_readiness(session, case).reasons))
    if Status(case.status) not in (Status.READY, Status.FAILED):
        reasons = case_readiness(session, case).reasons
        raise AnalysisError(" ".join(reasons) or "This case is not ready for analysis.")
    case.status = Status.QUEUED.value
    case.analysis_attempts = 0
    case.analysis_error = ""
    case.updated_at = utcnow()
    session.add(case)
    audit.record(session, Action.ANALYSIS, user_id=by, entity="case", entity_id=case.case_code, detail="queued")


def run(session: Session, case_id: str, client: InferenceClient, store: ImageStore, attempt: int = 0) -> ExamCase:
    """One attempt (0 = the first). Raises on any failure so the job queue can retry it."""
    case = get_case(session, case_id)
    if case is None:
        raise AnalysisError("case not found")
    if Status(case.status) is Status.COMPLETED:
        return case  # a duplicate job after success changes nothing
    info = client.model()
    mv = models_registry.require_active(session, info)
    thresholds = Thresholds(mv.t_low, mv.t_high)

    case.status = Status.ANALYSING.value
    case.analysis_attempts = attempt + 1
    session.add(case)
    session.flush()

    by_breast: dict[str, list[CaseImage]] = defaultdict(list)
    for image in case_images(session, case.case_id):
        by_breast[image.laterality].append(image)
    for old in session.exec(select(BreastResult).where(BreastResult.case_id == case.case_id)):
        session.delete(old)  # a retried attempt replaces any partial result
    session.flush()

    tiers = []
    for laterality, images in sorted(by_breast.items()):
        images.sort(key=lambda i: VIEW_ORDER[i.view])
        files = [
            (f"{Laterality(laterality).value}-{i.view}{EXTENSION[i.file_kind]}", store.get(i.blob_uri)) for i in images
        ]
        res = client.predict(files)
        if res.get("model_version") != mv.model_version_id:
            raise models_registry.ModelNotActive("the model changed during the analysis")
        p_cal = float(res["probability_malignant"])
        if (mv.t_low, mv.t_high) == (mv.bundle_t_low, mv.bundle_t_high):
            tier = check_tier(p_cal, str(res["risk_tier"]), thresholds)  # the service must agree with the rule
        else:
            tier = assign_tier(p_cal, thresholds)  # locally approved thresholds (FR-23, NFR-12) take precedence
        heatmaps = []
        for image, view in zip(images, res.get("views", []), strict=False):
            png = view.get("heatmap_original_png_base64")
            if not png:
                continue
            uri = store.put(f"{case.case_id}/heatmaps/{image.image_id}.png", base64.b64decode(png))
            heatmaps.append(
                {
                    "image_id": str(image.image_id),
                    "view": image.view,
                    "blob_uri": uri,
                    "geometry": view.get("geometry", {}),
                }
            )
        raw = {k: float(v) for k, v in (res.get("model_contributions") or {}).items()}
        session.add(BreastResult(
            case_id=case.case_id, laterality=laterality, model_version_id=mv.model_version_id,
            n_views=int(res.get("n_views", len(images))), probability_raw=float(res["probability_uncalibrated"]),
            probability_cal=p_cal, tier=tier.value, heatmaps_json=heatmaps, latency_s=res.get("latency_s"),
            n_features=res.get("n_features_used"),
            contributions_json={"raw": raw, "share": contribution_shares(raw)},
        ))  # fmt: skip
        tiers.append(tier)

    case.priority_tier = (case_tier(tiers) or tiers[0]).value if tiers else None
    case.status = Status.COMPLETED.value
    case.analysis_error = ""
    case.updated_at = utcnow()
    session.add(case)
    audit.record(
        session,
        Action.ANALYSIS,
        entity="case",
        entity_id=case.case_code,
        detail=f"completed with {mv.model_version_id}: tier {case.priority_tier}",
    )
    return case


def record_failure(session: Session, case_id: str, message: str, *, final: bool, attempt: int = 0) -> None:
    """After each failed attempt: keep the reason; after the last retry, flag the case as failed (FR-07)."""
    case = get_case(session, case_id)
    if case is None:
        return
    case.analysis_attempts = attempt + 1
    case.analysis_error = message[:500]
    case.status = (Status.FAILED if final else Status.QUEUED).value
    case.updated_at = utcnow()
    session.add(case)
    outcome = "flagged as failed" if final else f"will retry (up to {MAX_RETRIES} retries)"
    detail = f"attempt {case.analysis_attempts} failed, {outcome}: {message}"
    audit.record(session, Action.ANALYSIS, entity="case", entity_id=case.case_code, detail=detail)


def results(session: Session, case_id: uuid.UUID) -> list[BreastResult]:
    return list(session.exec(select(BreastResult).where(BreastResult.case_id == case_id)))
