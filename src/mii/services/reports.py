"""PDF report (FR-18, W10): images with heat-map, result per breast, the reader's decision and impression,
model version and thresholds, and the decision-support statement. Signed reports are stored encrypted."""

from __future__ import annotations

import hashlib
import io
import uuid
from dataclasses import dataclass
from datetime import datetime

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas
from sqlmodel import Session, col, select

from mii.db.models import ExamCase, Patient, Report, User, utcnow
from mii.domain.audit import Action
from mii.domain.images import slot_label
from mii.domain.review import BIRADS
from mii.domain.validators import PHILHEALTH_LIKE, age_group
from mii.services import analysis, audit, display, models_registry, review
from mii.services.cases import case_images
from mii.services.storage import ImageStore

DISCLAIMER = "Decision support output. The final interpretation is the radiologist's. Not a diagnosis."
HEATMAP_NOTE = "Heat-maps show the regions that most influenced the score; they are not lesion outlines."
INK, INK2, PINE = colors.HexColor("#1E2B33"), colors.HexColor("#4A5862"), colors.HexColor("#2F5D50")
TIER_INK = {"High": "#B0412E", "Intermediate": "#8A560C", "Low": "#3D6A93"}
SIDE = {"R": "Right breast", "L": "Left breast"}


class ReportError(ValueError):
    """The report can't be signed yet; the message says why."""


@dataclass(frozen=True)
class Options:
    images: bool = True
    contributions: bool = True
    model: bool = True
    impression: bool = True


def build(
    session: Session,
    store: ImageStore,
    case: ExamCase,
    *,
    impression: str,
    signer: str,
    options: Options = Options(),
    signed_at: datetime | None = None,
) -> bytes:  # noqa: B008
    patient = session.get(Patient, case.patient_id)
    results = sorted(analysis.results(session, case.case_id), key=lambda r: r.laterality, reverse=True)
    rv = review.get_review(session, case.case_id)
    mv = models_registry.active(session)
    buf = io.BytesIO()
    c = Canvas(buf, pagesize=A4, pageCompression=1)
    c.setTitle(f"MII report {case.case_code}")
    c.setAuthor("MII decision support")
    width, height = A4
    x0, y = 18 * mm, height - 22 * mm

    def text(s: str, size: float = 10, colour: object = INK, bold: bool = False, dy: float = 5.5 * mm) -> None:
        nonlocal y
        c.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        c.setFillColor(colour)
        c.drawString(x0, y, s)
        y -= dy

    text("MII screening report", 18, PINE, True, 8 * mm)
    text(f"{(signed_at or utcnow()):%d %b %Y %H:%M} · {case.case_code}", 10, INK2)
    ag = age_group(patient.birth_year, case.exam_date.year) if patient else ""
    code = patient.pseudonym_code if patient else ""
    density = case.density or "unknown"
    text(f"Patient code {code} · age group {ag} · density {density} · exam {case.exam_date} · {case.facility}",
         10, INK2, dy=9 * mm)  # fmt: skip

    tier = case.priority_tier or ""
    top = max((r.probability_cal for r in results if r.tier == tier), default=0.0)
    text(f"{tier} priority · {top:.2f}", 15, colors.HexColor(TIER_INK.get(tier, "#1E2B33")), True, 7 * mm)
    if rv is not None:
        decided = "Accepted by reader" if rv.decision == "accept" else f"Reader changed the tier to {rv.reader_tier}"
        birads = f" · BI-RADS {BIRADS[rv.birads]}" if rv.birads else ""
        text(decided + birads, 11, INK, dy=8 * mm)

    for r in results:
        line = f"{SIDE[r.laterality]}: {r.tier}, calibrated probability {r.probability_cal:.2f} ({r.n_views} view" \
               f"{'s' if r.n_views != 1 else ''})"  # fmt: skip
        text(line, 10.5, INK, True)
        if options.contributions:
            shares = (r.contributions_json or {}).get("share", {})
            text(
                "   CNN shares: " + ", ".join(f"{k} {v:.2f}" for k, v in sorted(shares.items(), key=lambda kv: -kv[1])),
                9.5,
                INK2,
            )
    y -= 2 * mm

    if options.images:
        heat_by_image = {h["image_id"]: h for r in results for h in r.heatmaps_json}
        imgs = case_images(session, case.case_id)
        box_w, box_h, gap = 42 * mm, 54 * mm, 4 * mm
        x = x0
        for img in imgs:
            png = display.mammogram_png(store.get(img.blob_uri), img.file_kind)
            h = heat_by_image.get(str(img.image_id))
            if h is not None:
                size = ImageReader(io.BytesIO(png)).getSize()
                png = display.overlay_png(
                    png, display.heatmap_png(store.get(h["blob_uri"]), (int(size[0]), int(size[1])))
                )
            c.drawImage(ImageReader(io.BytesIO(png)), x, y - box_h, box_w, box_h, preserveAspectRatio=True, anchor="c")
            c.setFont("Helvetica-Bold", 9)
            c.setFillColor(INK)
            c.drawString(x, y - box_h - 4 * mm, slot_label(img.laterality, img.view))
            x += box_w + gap
        y -= box_h + 10 * mm
        text(HEATMAP_NOTE, 9, INK2, dy=7 * mm)

    if options.impression and impression.strip():
        text("Reader impression", 11, INK, True)
        c.setFont("Helvetica", 10)
        for line in _wrap(impression.strip(), 95):
            text(line, 10, INK)
        y -= 2 * mm

    if options.model and mv is not None:
        text(
            f"Model {mv.model_version_id} · thresholds {mv.t_low:.3f} / {mv.t_high:.3f} · per breast, CC + MLO", 9, INK2
        )
    text(DISCLAIMER, 9.5, INK, True, 9 * mm)
    text(f"Signed: {signer}", 10.5, INK, True)
    c.showPage()
    c.save()
    return buf.getvalue()


def _wrap(s: str, width: int) -> list[str]:
    words, lines, line = s.split(), [], ""
    for w in words:
        if len(line) + len(w) + 1 > width:
            lines.append(line)
            line = w
        else:
            line = f"{line} {w}".strip()
    return [*lines, line] if line else lines


def sign(
    session: Session, store: ImageStore, case: ExamCase, *, impression: str, by: uuid.UUID, options: Options = Options()
) -> Report:  # noqa: B008
    if review.get_review(session, case.case_id) is None:
        raise ReportError("Accept or override the tier before signing the report.")
    if PHILHEALTH_LIKE.search(impression):
        raise ReportError("The impression looks like it contains a PhilHealth number. Remove it.")
    user = session.get(User, by)
    signer = user.full_name if user else "unknown"
    pdf = build(session, store, case, impression=impression, signer=signer, options=options)
    report_id = uuid.uuid4()
    uri = store.put(f"{case.case_id}/reports/{report_id}.pdf", pdf)
    report = Report(report_id=report_id, case_id=case.case_id, signed_by=by, blob_uri=uri,
                    sha256=hashlib.sha256(pdf).hexdigest(), impression=impression.strip()[:2000])  # fmt: skip
    session.add(report)
    session.flush()
    audit.record(
        session, Action.EXPORT, user_id=by, entity="report", entity_id=case.case_code, detail="signed PDF report"
    )
    return report


def latest(session: Session, case_id: uuid.UUID) -> Report | None:
    q = select(Report).where(Report.case_id == case_id).order_by(col(Report.signed_at).desc())
    return session.exec(q).first()
