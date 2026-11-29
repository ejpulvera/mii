"""W10 Report preview and signing (FR-18). Radiologists only; signing needs a review first."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Any

from nicegui import run, ui

from mii.db.models import Patient
from mii.db.session import session_scope
from mii.domain.access import Screen
from mii.domain.review import BIRADS
from mii.domain.validators import age_group
from mii.services import analysis, models_registry, reports, review
from mii.services.cases import get_case
from mii.services.storage import image_store
from mii.web.components import tier_badge
from mii.web.theme import T


def _sign(case_id: str, impression: str, user_id: str, options: reports.Options) -> tuple[bool, str]:
    """Runs in a worker thread: drawing the images into the PDF takes a moment."""
    try:
        with session_scope() as db:
            case = get_case(db, case_id)
            assert case is not None
            rep = reports.sign(db, image_store(), case, impression=impression, by=uuid.UUID(user_id), options=options)
            return True, str(rep.report_id)
    except reports.ReportError as exc:
        return False, str(exc)


def register_page(
    guard: Callable[[Screen], Any], shell: Callable[[str], None], session: Callable[[], dict[str, Any]]
) -> None:
    @ui.page("/report/{case_id}", title="MII · Report")
    def report(case_id: str) -> Any:
        if (refused := guard(Screen.CASE_RESULT)) is not None:
            return refused
        user_id = session()["user_id"]
        with session_scope() as db:
            case = get_case(db, case_id)
            if case is None or not case.priority_tier:
                shell("Report")
                ui.label("This case has no result to report.").classes("mii-card p-6")
                return None
            patient = db.get(Patient, case.patient_id)
            rv = review.get_review(db, case.case_id)
            res = sorted(analysis.results(db, case.case_id), key=lambda r: r.laterality, reverse=True)
            mv = models_registry.active(db)
            last = reports.latest(db, case.case_id)
            info = {
                "code": case.case_code,
                "patient": patient.pseudonym_code if patient else "",
                "age": age_group(patient.birth_year, case.exam_date.year) if patient else "",
                "density": case.density or "unknown",
                "exam": case.exam_date,
                "tier": case.priority_tier,
                "p": max((r.probability_cal for r in res if r.tier == case.priority_tier), default=0.0),
                "breasts": [(r.laterality, r.tier, r.probability_cal, r.n_views) for r in res],
                "review": (rv.decision, rv.reader_tier, rv.birads, rv.override_reason) if rv else None,
                "model": f"{mv.model_version_id} · thresholds {mv.t_low:.3f} / {mv.t_high:.3f}" if mv else "",
                "last": (str(last.report_id), last.signed_at) if last else None,
            }
        shell("Report preview")
        ui.label(f"{info['code']} · review before signing").style(f"color:{T['ink2']}")
        with ui.row().classes("w-full gap-5 items-start no-wrap"):
            with ui.card().classes("mii-card p-8 grow gap-2").mark("report-preview"):
                ui.label("MII screening report").classes("text-2xl font-bold").style(f"color:{T['pine']}")
                ui.label(
                    f"{info['code']} · patient code {info['patient']} · age group {info['age']} · "
                    f"density {info['density']} · exam {info['exam']}"
                )
                with ui.row().classes("items-center gap-3"):
                    tier_badge(info["tier"], large=True)
                    ui.label(f"{info['p']:.2f}").classes("text-2xl font-bold")
                for lat, tier, p, n in info["breasts"]:
                    side = "Right" if lat == "R" else "Left"
                    ui.label(f"{side} breast: {tier}, {p:.2f} ({n} view{'s' if n != 1 else ''})").classes("text-sm")
                if info["review"] is None:
                    ui.label("Not yet reviewed: accept or override the tier first, then sign.").props(
                        'role="alert"'
                    ).style(f"color:{T['high']}")
                else:
                    decision, reader, birads, reason = info["review"]
                    ui.label(
                        ("Accepted by reader" if decision == "accept" else f"Reader changed the tier to {reader}")
                        + (f" · BI-RADS {BIRADS[birads]}" if birads else "")
                    ).classes("font-bold")
                ui.label("Reader impression").classes("font-bold mt-2")
                impression = (
                    ui.textarea(value=(info["review"] or (None, None, None, ""))[3] or "")
                    .props("outlined autogrow")
                    .classes("w-full")
                    .mark("impression")
                )
                ui.label(f"Model {info['model']} · per breast, CC + MLO").classes("text-sm").style(f"color:{T['ink2']}")
                ui.label("Decision support output. The final interpretation is the radiologist's.").classes(
                    "text-sm font-bold"
                )
            with ui.card().classes("mii-card p-6 w-80 shrink-0 gap-2"):
                ui.label("Include").classes("font-bold")
                inc = {
                    k: ui.checkbox(label, value=True)
                    for k, label in (
                        ("images", "Images with heat-map"),
                        ("contributions", "Per-CNN contributions"),
                        ("model", "Model version and thresholds"),
                        ("impression", "Reader impression"),
                    )
                }
                ui.label("Saved as an encrypted PDF to the case record. Patient code only.").classes("text-sm").style(
                    f"color:{T['ink2']}"
                )
                status = ui.label("").classes("text-sm")

                async def sign() -> None:
                    opts = reports.Options(**{k: bool(v.value) for k, v in inc.items()})
                    ok, value = await run.io_bound(_sign, case_id, impression.value or "", user_id, opts)
                    if not ok:
                        status.text = value
                        status.style(f"color:{T['high']}")
                        return
                    status.text = "Signed and saved."
                    ui.download.from_url(f"/media/reports/{value}.pdf")

                btn = ui.button("Sign and save PDF", on_click=sign).classes("w-full").mark("sign-report")
                if info["review"] is None:
                    btn.props("disable")
                if info["last"]:
                    rid, at = info["last"]
                    ui.button(
                        f"Download last signed ({at:%d %b %H:%M})",
                        on_click=lambda: ui.download.from_url(f"/media/reports/{rid}.pdf"),
                    ).props("flat")
                ui.button("Back to case", on_click=lambda: ui.navigate.to(f"/read/{case_id}")).props("flat")
        return None
