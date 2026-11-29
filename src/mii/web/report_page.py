"""W10 Report preview and signing (FR-18). Radiologists only; signing needs a review first."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import date
from typing import Any

from nicegui import run, ui

from mii.db.models import Patient, User
from mii.db.session import session_scope
from mii.domain.access import Screen
from mii.domain.review import BIRADS
from mii.domain.triage import Tier
from mii.domain.validators import age_group
from mii.services import analysis, models_registry, reports, review
from mii.services.cases import case_images, get_case
from mii.services.storage import image_store
from mii.web import layout
from mii.web.components import TIER_COLOUR, logo_svg, tier_icon_svg
from mii.web.theme import T

SIDE = {"R": "right", "L": "left"}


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
    guard: Callable[[Screen], Any], shell: Callable[..., Any], session: Callable[[], dict[str, Any]]
) -> None:
    @ui.page("/report/{case_id}", title="MII · Report")
    def report(case_id: str) -> Any:
        if (refused := guard(Screen.CASE_RESULT)) is not None:
            return refused
        user_id = session()["user_id"]
        with session_scope() as db:
            case = get_case(db, case_id)
            if case is None or not case.priority_tier:
                shell("Report preview", "", Screen.WORKLIST)
                ui.label("This case has no result to report.").classes("mii-card p-6")
                return None
            patient = db.get(Patient, case.patient_id)
            me = db.get(User, uuid.UUID(user_id))
            rv = review.get_review(db, case.case_id)
            res = sorted(analysis.results(db, case.case_id), key=lambda r: r.laterality, reverse=True)
            mv = models_registry.active(db)
            last = reports.latest(db, case.case_id)
            top = next((r for r in res if r.tier == case.priority_tier), res[0] if res else None)
            views = [
                (i.view, str(i.image_id))
                for i in case_images(db, case.case_id)
                if top is not None and i.laterality == top.laterality
            ]
            info = {
                "code": case.case_code,
                "patient": patient.pseudonym_code if patient else "",
                "age": age_group(patient.birth_year, case.exam_date.year) if patient else "",
                "density": case.density or "unknown",
                "exam": case.exam_date,
                "tier": case.priority_tier,
                "p": top.probability_cal if top else 0.0,
                "side": SIDE.get(top.laterality, "") if top else "",
                "breasts": [(r.laterality, r.tier, r.probability_cal, r.n_views) for r in res],
                "review": (rv.decision, rv.reader_tier, rv.birads, rv.override_reason) if rv else None,
                "model": f"{mv.model_version_id} · thresholds {mv.t_low:.3f} / {mv.t_high:.3f}" if mv else "",
                "last": (str(last.report_id), last.signed_at) if last else None,
                "views": sorted(views, key=lambda v: v[0]),
                "signer": me.full_name if me else "",
            }
        shell("Report preview", f"{info['code']} · review before signing", Screen.WORKLIST)
        tier = Tier(info["tier"])
        fg, bg = (T[k] for k in TIER_COLOUR[tier])
        with ui.element("div").classes("mii-split-report"):
            with (
                ui.element("div").classes("mii-desk"),
                ui.element("article").classes("mii-paper").mark("report-preview"),
            ):
                with (
                    ui.row()
                    .classes("w-full items-center justify-between no-wrap pb-4")
                    .style(f"border-bottom:1.5px solid {T['line']}")
                ):
                    ui.html(
                        f'{logo_svg(30)}<b style="font-size:16px;margin-left:10px">MII screening report</b>'
                    ).classes("flex items-center")
                    ui.label(f"{date.today():%d %b %Y}").classes("text-[12px] mii-muted")
                ui.html(
                    '<dl class="mii-kv" style="grid-template-columns:90px 1fr 90px 1fr;gap:10px 12px;font-size:12px;'
                    'margin:16px 0 18px">'
                    f"<dt>Case</dt><dd>{info['code']}</dd><dt>Patient code</dt><dd>{info['patient']}</dd>"
                    f"<dt>Age group</dt><dd>{info['age']}</dd><dt>Density</dt><dd>{info['density']}</dd></dl>"
                ).classes("w-full")
                with ui.element("div").classes("tierbox w-full").style(f"background:{bg}"):
                    ui.html(
                        f'<div style="display:flex;align-items:center;gap:10px;color:{fg};font-size:16px;'
                        'font-weight:700">'
                        f"{tier_icon_svg(tier, 17)}{tier.value} priority · {info['p']:.2f}</div>"
                    )
                    if info["review"] is None:
                        ui.label("Not yet reviewed: accept or override the tier first, then sign.").props(
                            'role="alert"'
                        ).classes("text-[12px] mt-1").style(f"color:{T['high']}")
                    else:
                        decision, reader, birads, _ = info["review"]
                        ui.label(
                            ("Accepted by reader" if decision == "accept" else f"Reader changed the tier to {reader}")
                            + (f" · BI-RADS {BIRADS[birads]}" if birads else "")
                        ).classes("text-[12px] mt-1").style(f"color:{T['ink']}")
                if info["views"]:
                    ui.html(
                        '<div class="imgs">'
                        + "".join(
                            f'<div><img src="/media/images/{iid}.png" alt="{info["side"]} {view}">'
                            f'<img src="/media/heatmaps/{iid}.png" alt="" style="opacity:.55"></div>'
                            for view, iid in info["views"][:2]
                        )
                        + "</div>"
                    ).classes("w-full mt-5")
                ui.label("Reader impression").classes("font-bold text-[12px] mt-5")
                impression = (
                    ui.textarea(
                        placeholder="Write your impression (no names or PhilHealth numbers).",
                        value=(info["review"] or (None, None, None, ""))[3] or "",
                    )
                    .props('outlined autogrow dense aria-label="Reader impression"')
                    .classes("w-full mt-1")
                    .mark("impression")
                )
                ui.label(f"Model {info['model']} · per breast, CC + MLO").classes("text-[11px] mii-muted mt-6")
                ui.label("Decision support output. The final interpretation is the radiologist's.").classes(
                    "text-[11px] mii-muted mt-1"
                )
                ui.element("div").classes("mt-10").style(f"width:200px;border-top:1.4px solid {T['line2']}")
                ui.label(f"Signature: {info['signer']}").classes("text-[11px] mii-muted mt-2")
            with ui.column().classes("gap-4 w-full"):
                with layout.card("p-[30px] w-full flex flex-col gap-3"):
                    ui.label("Include").classes("mii-h3 mb-2")
                    inc = {
                        k: ui.switch(label, value=k != "contributions").classes("-ml-2")
                        for k, label in (
                            ("images", "Images with heat-map"),
                            ("contributions", "Per-CNN contributions"),
                            ("model", "Model version and thresholds"),
                            ("impression", "Reader impression"),
                        )
                    }
                    ui.label("Saved as PDF to the case record.").classes("text-[13px] mii-muted mt-4")
                    ui.label("Encrypted, patient code only.").classes("text-[13px] mii-muted")
                status = ui.label("").classes("text-sm").props('role="status"')

                async def sign() -> None:
                    btn.props("loading")
                    opts = reports.Options(**{k: bool(v.value) for k, v in inc.items()})
                    ok, value = await run.io_bound(_sign, case_id, impression.value or "", user_id, opts)
                    btn.props(remove="loading")
                    if not ok:
                        status.text = value
                        status.style(f"color:{T['high']}")
                        return
                    status.text = "Signed and saved."
                    status.style(f"color:{T['pine']}")
                    ui.download.from_url(f"/media/reports/{value}.pdf")

                btn = (
                    ui.button("Sign and save PDF", on_click=sign)
                    .classes("w-full")
                    .style("min-height:50px")
                    .mark("sign-report")
                )
                if info["review"] is None:
                    btn.props("disable")
                if info["last"]:
                    rid, at = info["last"]
                    ui.button(
                        f"Download last signed ({at:%d %b %H:%M})",
                        on_click=lambda: ui.download.from_url(f"/media/reports/{rid}.pdf"),
                    ).classes("mii-quiet w-full")
                ui.button("Back to case", on_click=lambda: ui.navigate.to(f"/read/{case_id}")).classes(
                    "mii-quiet w-full"
                ).style("min-height:50px")
        return None
