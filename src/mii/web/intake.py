"""W3 Register case and upload (FR-04, FR-05, FR-06). Technologists only (Screen.REGISTER_CASE)."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import date
from html import escape
from typing import Any

from nicegui import events, run, ui

from mii import jobs
from mii.db.models import Patient, User
from mii.db.session import session_scope
from mii.domain.access import Screen
from mii.domain.analysis import MAX_RETRIES
from mii.domain.audit import Action
from mii.domain.cases import DENSITIES, EDITABLE, Status
from mii.domain.images import MAX_UPLOAD_BYTES, SLOTS, IntakeError, Laterality, View, slot_label
from mii.domain.validators import ValidationError, age_group, validate_patient_code
from mii.services import analysis, audit
from mii.services.cases import (
    CaseError,
    add_image,
    case_images,
    case_readiness,
    get_case,
    recent_cases,
    register_case,
    remove_image,
)
from mii.services.storage import image_store
from mii.web import layout
from mii.web.components import status_pill
from mii.web.theme import T

STATUS_TEXT = {
    Status.DRAFT: "Draft: images missing or need fixing",
    Status.READY: "Ready for analysis",
    Status.QUEUED: "Queued",
    Status.ANALYSING: "Analysing",
    Status.COMPLETED: "Completed",
    Status.REVIEWED: "Reviewed by a radiologist",
    Status.FAILED: "Analysis failed",
}
BREAST = {Laterality.RIGHT: "Right breast", Laterality.LEFT: "Left breast"}


def _store_upload(case_id: str, data: bytes, lat: Laterality, view: View, user_id: str) -> tuple[bool, str]:
    """Runs in a worker thread: decoding a 50 MB DICOM must not freeze other users' screens."""
    with session_scope() as db:
        case = get_case(db, case_id)
        if case is None:
            return False, "This case no longer exists."
        try:
            result = add_image(db, image_store(), case, data, lat, view, by=uuid.UUID(user_id))
        except IntakeError as exc:
            return False, str(exc)
        return result.quality.passed, f"{slot_label(lat, view)}: {result.quality.message}"


def register_pages(
    protected: Callable[..., Callable[[Callable[[], None]], Any]],
    guard: Callable[[Screen], Any],
    shell: Callable[..., Any],
    session: Callable[[], dict[str, Any]],
) -> None:
    @protected(Screen.REGISTER_CASE, "Register case and upload", "Step 1 of 2 · use pseudonymised codes only")
    def new_case() -> None:
        user_id = uuid.UUID(session()["user_id"])
        with ui.element("div").classes("mii-split-form"):
            with layout.card("p-8 flex flex-col gap-1").mark("case-details"):
                ui.label("Case details").classes("mii-h2 mb-3")
                code = (
                    ui.input("Patient code", placeholder="PT-2026-0187", validation=lambda v: _code_problem(v))
                    .props('outlined stack-label hint="Format PT-YYYY-NNNN. Names and PhilHealth numbers are blocked."')
                    .classes("w-full mii-above")
                )
                with ui.element("div").classes("grid grid-cols-2 gap-4 w-full mt-3"):
                    year = (
                        ui.number("Birth year", format="%d", min=1900, max=date.today().year, placeholder="e.g. 1968")
                        .props('outlined stack-label hint="Shown as an age group"')
                        .classes("mii-above")
                    )
                    exam = (
                        ui.input("Exam date", value=date.today().isoformat())
                        .props('outlined stack-label type="date"')
                        .classes("mii-above")
                    )
                ui.label("Breast density (optional)").classes("mii-label mt-6 mb-3")
                density = (
                    ui.toggle([*DENSITIES, "Unknown"], value="Unknown")
                    .props("unelevated no-caps spread")
                    .classes("mii-density w-full")
                )
                facility = (
                    ui.input("Referring clinic or screening site", placeholder="e.g. Cebu screening programme, site 2")
                    .props("outlined stack-label")
                    .classes("w-full mii-above mt-4")
                )
                error = ui.label("").props('role="alert"').classes("mt-2").style(f"color:{T['high']}")

                def create() -> None:
                    try:
                        exam_date = date.fromisoformat(exam.value or "")
                        birth_year = int(year.value) if year.value is not None else 0
                    except ValueError:
                        error.text = "Enter the exam date and the birth year."
                        return
                    try:
                        with session_scope() as db:
                            case = register_case(
                                db, patient_code=code.value or "", birth_year=birth_year, exam_date=exam_date,
                                facility=facility.value or "", by=user_id,
                                density=None if density.value == "Unknown" else density.value,
                            )  # fmt: skip
                            case_id = case.case_id
                    except CaseError as exc:
                        error.text = str(exc)
                        return
                    ui.navigate.to(f"/cases/{case_id}/images")

                ui.label("Not saved yet. Save the details to add the images.").classes("text-[13px] mii-faint mt-3")
            with layout.card("p-8 flex flex-col gap-3"):
                _mammograms_head()
                with ui.element("div").classes("mii-tiles"):
                    for lat, view in SLOTS:
                        with ui.element("div").classes("mii-drop off").props(f'aria-label="{slot_label(lat, view)}"'):
                            ui.icon("north", size="40px").style(f"color:{T['ink3']}")
                            ui.label(slot_label(lat, view)).classes("font-bold")
                            ui.label("after the details are saved").classes("text-[13px] mii-faint")
                with ui.row().classes("w-full items-center justify-between gap-3 mt-2"):
                    ui.label("0 of 4 views ready").classes("text-sm mii-muted")
                    with ui.row().classes("gap-3"):
                        ui.button("Save draft", on_click=create).style("min-width:140px").mark("save-draft")
                        ui.button("Run analysis").props("disable").style("min-width:160px")
        _recent(user_id)

    @ui.page("/cases/{case_id}/images", title="MII · Case images")
    def case_images_page(case_id: str) -> Any:
        if (refused := guard(Screen.REGISTER_CASE)) is not None:
            return refused
        user_id = session()["user_id"]
        with session_scope() as db:
            case = get_case(db, case_id)
            if case is not None:
                audit.record(db, Action.VIEW, user_id=uuid.UUID(user_id), entity="case", entity_id=case.case_code)
                case_code, status = case.case_code, Status(case.status)
        if case is None:
            shell("Case not found", "", Screen.REGISTER_CASE)
            ui.label("This case does not exist. Go back to New case.").classes("mii-card p-6")
            return None
        if status in EDITABLE:
            shell("Register case and upload", f"Step 2 of 2 · {case_code} · add the views, then run analysis",
                  Screen.REGISTER_CASE)  # fmt: skip
        else:
            shell(f"Analysing case {case_code}", PROGRESS_SUB, Screen.REGISTER_CASE)
        _render_case(case_id, user_id)
        return None


PROGRESS_SUB = "About 9 s per breast on the CPU service (up to 2 min from a cold start). You can leave this page."


def _mammograms_head() -> None:
    ui.label("Mammograms").classes("mii-h2")
    ui.label("CC + MLO of each breast, scored together. DICOM, PNG or JPEG, up to 50 MB.").classes(
        "text-[13px] mii-muted mb-2"
    )


def _recent(user_id: uuid.UUID) -> None:
    with session_scope() as db:
        cases = [(c.case_id, c.case_code, c.exam_date, Status(c.status)) for c in recent_cases(db, user_id)][:8]
    if not cases:
        return
    cols = "130px 130px minmax(160px, 1fr)"
    with layout.card("p-6 w-full mt-6 flex flex-col"):
        ui.label("Your recent cases").classes("mii-h3 px-4 pb-2")
        with ui.element("div").classes("mii-table"):
            layout.table_head(cols, ["Case", "Exam date", "Status"])
            for cid, ccode, cdate, status in cases:
                row = layout.table_row(cols, classes="link").on(
                    "click", lambda _=None, c=cid: ui.navigate.to(f"/cases/{c}/images")
                )
                with row:
                    ui.link(ccode, f"/cases/{cid}/images").classes("mii-cell-strong no-underline")
                    ui.label(f"{cdate:%d %b %Y}").classes("mii-muted")
                    ui.label(STATUS_TEXT[status]).classes("text-sm mii-muted")


def _code_problem(value: str | None) -> str | None:
    if not value:
        return None
    try:
        validate_patient_code(value)
    except ValidationError as exc:
        return str(exc)
    return None


def _render_case(case_id: str, user_id: str) -> None:
    @ui.refreshable
    def body() -> None:
        with session_scope() as db:
            case = get_case(db, case_id)
            assert case is not None
            patient = db.get(Patient, case.patient_id)
            images = {(Laterality(i.laterality), View(i.view)): i for i in case_images(db, case.case_id)}
            ready = case_readiness(db, case)
            status = Status(case.status)
            error = case.analysis_error
            results = {r.laterality: r for r in analysis.results(db, case.case_id)}
            model = ", ".join(sorted({r.model_version_id for r in results.values()}))
            submitter = db.get(User, case.created_by)
            info = {
                "code": case.case_code,
                "patient": patient.pseudonym_code if patient else "",
                "age": age_group(patient.birth_year, case.exam_date.year) if patient else "",
                "exam": f"{case.exam_date:%d %b %Y}",
                "facility": case.facility or "—",
                "density": case.density or "unknown",
                "saved": case.updated_at,
                "by": submitter.full_name if submitter else "",
                "tier": case.priority_tier,
            }
        if status in EDITABLE:
            _upload_screen(case_id, user_id, info, images, ready, status, body.refresh)
        else:
            _progress_screen(case_id, user_id, info, images, results, status, error, model, body.refresh)

    body()


def _summary(info: dict[str, Any], images: dict[tuple[Laterality, View], Any] | None = None) -> None:
    rows = [("Patient code", info["patient"]), ("Age group", info["age"]), ("Exam date", info["exam"]),
            ("Density", info["density"]), ("Referring clinic", info["facility"])]  # fmt: skip
    if images is not None:
        rows.append(("Views", ", ".join(slot_label(*s) for s in SLOTS if s in images) or "none yet"))
    ui.html(
        '<dl class="mii-kv">' + "".join(f"<dt>{k}</dt><dd>{escape(str(v))}</dd>" for k, v in rows) + "</dl>"
    ).classes("w-full")


def _upload_screen(
    case_id: str,
    user_id: str,
    info: dict[str, Any],
    images: dict[tuple[Laterality, View], Any],
    ready: Any,
    status: Status,
    refresh: Callable[[], None],
) -> None:
    async def run_analysis() -> None:
        try:
            with session_scope() as db:
                case = get_case(db, case_id)
                assert case is not None
                analysis.submit(db, case, by=uuid.UUID(user_id))
        except analysis.AnalysisError as exc:
            ui.notify(str(exc), type="warning")
            return
        await jobs.enqueue(case_id)
        ui.navigate.to(f"/cases/{case_id}/images")

    with ui.element("div").classes("mii-split-form mii-fade"):
        with layout.card("p-8 flex flex-col gap-4").mark("case-details"):
            with ui.row().classes("w-full items-center justify-between"):
                ui.label("Case details").classes("mii-h2")
                ui.html(status_pill(info["code"], "ok"))
            _summary(info)
            ui.label(f"Draft saved {info['saved']:%H:%M}").classes("text-[13px] mii-faint mt-auto")
        with layout.card("p-8 flex flex-col gap-3"):
            _mammograms_head()
            with ui.element("div").classes("mii-tiles"):
                for lat, view in SLOTS:
                    _slot(case_id, user_id, lat, view, images.get((lat, view)), refresh)
            n_ok = sum(1 for i in images.values() if i.check_passed)
            colour = "pine" if status is Status.READY else "mid"
            with ui.row().classes("w-full items-center gap-2 mt-1"):
                ui.label(STATUS_TEXT[status]).classes("font-bold text-sm").style(f"color:{T[colour]}")
                for lat in Laterality:
                    ui.label(f"{BREAST[lat]}: {ready.breasts[lat]}").classes("text-xs px-3 py-1 rounded-full").style(
                        f"background:{T['pine_s'] if ready.breasts[lat] == 'two views' else T['mid_s']}"
                    )
            for reason in ready.reasons:
                ui.label(reason).classes("text-sm").style(f"color:{T['mid']}")
            with ui.row().classes("w-full items-center justify-between gap-3 mt-2"):
                ui.label(f"{n_ok} of 4 views ready").classes("text-sm mii-muted")
                with ui.row().classes("gap-3"):
                    ui.button(
                        "Save draft", on_click=lambda: ui.notify("Saved. Images save as you upload them.")
                    ).classes("mii-quiet").style("min-width:140px")
                    button = ui.button("Run analysis", on_click=run_analysis).style("min-width:160px")
                    if status is not Status.READY:
                        button.props("disable")


STAGES = [
    ("Images received", "{views} · {mb} MB · encrypted at rest"),
    ("Quality check and preprocessing", "Breast crop, chest wall left, 1152 × 896, breast mask"),
]


def _progress_screen(
    case_id: str,
    user_id: str,
    info: dict[str, Any],
    images: dict[tuple[Laterality, View], Any],
    results: dict[str, Any],
    status: Status,
    error: str,
    model: str,
    refresh: Callable[[], None],
) -> None:
    async def retry() -> None:
        try:
            with session_scope() as db:
                case = get_case(db, case_id)
                assert case is not None
                analysis.submit(db, case, by=uuid.UUID(user_id))
        except analysis.AnalysisError as exc:
            ui.notify(str(exc), type="warning")
            return
        await jobs.enqueue(case_id)
        refresh()

    done_all = status in (Status.COMPLETED, Status.REVIEWED)
    sides = [lat for lat in Laterality if any(s[0] is lat for s in images)]
    mb = sum(i.size_bytes for i in images.values()) / 1e6
    steps: list[tuple[str, str, str]] = [
        ("done", "Images received", f"{len(images)} views · {mb:.1f} MB · encrypted at rest"),
        ("done", "Quality check and preprocessing", "Breast crop, chest wall left, 1152 × 896, breast mask"),
    ]
    running_seen = False
    for lat in sides:
        r = results.get(lat.value)
        if r is not None:
            steps.append(("done", f"{BREAST[lat]} scored", f"CNN features, BWM selection, classifier, Platt · "
                          f"{r.tier}, {r.probability_cal:.2f}"))  # fmt: skip
        elif status is Status.FAILED:
            steps.append(("todo", f"{BREAST[lat]} scored", "not finished"))
        else:
            steps.append(("todo" if running_seen else "now", f"{BREAST[lat]} scored",
                          "CNN features, BWM selection, classifier, Platt"))  # fmt: skip
            running_seen = True
    steps.append(("done" if done_all else "todo", "Explanation", "Grad-CAM of the final score, inside the breast"))
    steps.append(
        ("done" if done_all else "todo", "Tier assignment",
         f"Case tier {info['tier']} · the higher of the two breasts" if done_all
         else "Thresholds from the active model")
    )  # fmt: skip
    with ui.element("div").classes("mii-split mii-fade"):
        with ui.column().classes("gap-5 w-full min-w-0"):
            items = []
            for state, title, detail in steps:
                icon = (
                    '<i class="q-icon notranslate material-icons" aria-hidden="true">check</i>'
                    if state == "done"
                    else ""
                )
                spinner = '<span class="mii-spin"></span>' if state == "now" else ""
                where = {"done": "done", "now": "in progress", "todo": "waiting"}[state]
                items.append(
                    f'<li class="mii-step {state}"><div class="dot">{icon}{spinner}</div><div>'
                    f'<div class="t">{escape(title)} <span class="sr-only">({where})</span></div>'
                    f'<div class="d">{escape(detail)}</div></div></li>'
                )
            with layout.card("p-10 w-full"):
                ui.html('<ol class="mii-steps" aria-label="Analysis steps">' + "".join(items) + "</ol>")
            if status in (Status.QUEUED, Status.ANALYSING):
                ui.label("Analysing each breast. This takes under a minute; you can leave this page.").props(
                    'role="status"'
                ).classes("text-sm mii-muted")
                if error:
                    ui.label(f"Retrying after: {error}").classes("text-sm").style(f"color:{T['mid']}")
                ui.timer(3, refresh, once=True)
            elif done_all:
                with ui.row().classes("items-center gap-2"):
                    ui.icon("check_circle").style(f"color:{T['pine']}")
                    ui.label(f"Analysis completed with {model}. The case is on the radiologist's worklist.").props(
                        'role="status"'
                    )
            elif status is Status.FAILED:
                ui.label(f"Analysis failed after {MAX_RETRIES} retries: {error}").props('role="alert"').style(
                    f"color:{T['high']}"
                )
            with ui.row().classes("gap-4"):
                if status is Status.FAILED:
                    ui.button("Try again", on_click=retry).style("min-width:160px")
                if done_all:
                    ui.button("Register next case", on_click=lambda: ui.navigate.to("/cases/new")).style(
                        "min-width:200px"
                    )
                ui.button("Back to worklist", on_click=lambda: ui.navigate.to("/worklist")).classes("mii-quiet").style(
                    "min-width:190px"
                )
        with ui.column().classes("gap-6 w-full"):
            with layout.card("p-8 w-full flex flex-col gap-3"):
                ui.label("Case").classes("text-[13px] font-bold mii-faint")
                ui.label(f"{info['code']} · {info['patient']}").classes("text-[18px] font-bold mb-3")
                rows = [("Age group", info["age"]), ("Density", info["density"]),
                        ("Views", ", ".join(slot_label(*s) for s in SLOTS if s in images)),
                        ("Submitted", f"{info['saved']:%H:%M} by {info['by']}")]  # fmt: skip
                ui.html(
                    '<dl class="mii-kv" style="grid-template-columns:110px 1fr">'
                    + "".join(f"<dt>{k}</dt><dd>{escape(str(v))}</dd>" for k, v in rows)
                    + "</dl>"
                ).classes("w-full")
            with layout.card("p-8 w-full flex flex-col gap-3", glass=True):
                ui.label("While you wait").classes("mii-h3")
                ui.label(
                    "Results never appear on their own. The radiologist sees a notice on the worklist and opens the "
                    "case when ready to read it."
                ).classes("text-sm mii-muted")


def _slot(case_id: str, user_id: str, lat: Laterality, view: View, image: Any, refresh: Callable[[], None]) -> None:
    label = slot_label(lat, view)

    async def on_upload(e: events.UploadEventArguments) -> None:
        data = await e.file.read()
        ok, message = await run.io_bound(_store_upload, case_id, data, lat, view, user_id)
        if not ok:  # a passed check shows as the tick on the tile
            ui.notify(message, type="warning", multi_line=True, position="top-right")
        refresh()

    def on_remove() -> None:
        with session_scope() as db:
            case = get_case(db, case_id)
            if case is not None:
                remove_image(db, image_store(), case, lat, view, by=uuid.UUID(user_id))
        refresh()

    def uploader(text: str) -> None:
        ui.upload(
            label=f"{text} {label}", auto_upload=True, max_file_size=MAX_UPLOAD_BYTES, on_upload=on_upload,
            on_rejected=lambda: ui.notify("Upload failed: the file is larger than 50 MB.", type="warning"),
        ).props('flat accept=".dcm,.dicom,.png,.jpg,.jpeg,application/dicom,image/png,image/jpeg"').mark(
            f"upload-{label}"
        )  # fmt: skip

    if image is None:
        with ui.element("div").classes("mii-drop"):
            ui.icon("north", size="40px").style(f"color:{T['pine']}")
            ui.label(f"Drop {label} here").classes("font-bold")
            ui.label("or browse files").classes("text-[13px] font-bold").style(f"color:{T['pine']}")
            uploader("Add")
        return
    ok = image.check_passed
    with ui.element("div").classes("mii-tile"):
        ui.html(
            f'<img src="/media/images/{image.image_id}.png" alt="{label} as uploaded" loading="lazy">'
            f'<span class="tag">{label}</span>'
            f'<span class="ok{"" if ok else " bad"}" title="{escape(image.check_message)}">'
            f'<i class="q-icon notranslate material-icons" style="font-size:18px">{"check" if ok else "priority_high"}'
            "</i></span>"
        ).style("display:contents")
        with ui.element("div").classes("meta"):
            ui.label(
                f"{image.file_kind.upper()} · {image.width}×{image.height}" if ok else image.check_message
            ).classes("text-xs px-3 py-1 rounded-full truncate").style(
                f"background:rgba(255,255,255,.92);color:{T['ink'] if ok else T['high']};max-width:70%"
            )
            ui.button("Remove", on_click=on_remove).props(f'dense no-caps aria-label="Remove {label}"').classes(
                "mii-quiet mii-small"
            ).style("min-height:30px;padding:0 12px")
