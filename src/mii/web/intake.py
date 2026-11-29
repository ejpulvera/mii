"""W3 Register case and upload (FR-04, FR-05, FR-06). Technologists only (Screen.REGISTER_CASE)."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import date
from typing import Any

from nicegui import events, run, ui

from mii import jobs
from mii.db.models import Patient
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
    protected: Callable[[Screen, str], Callable[[Callable[[], None]], Any]],
    guard: Callable[[Screen], Any],
    shell: Callable[[str], None],
    session: Callable[[], dict[str, Any]],
) -> None:
    @protected(Screen.REGISTER_CASE, "Register case and upload")
    def new_case() -> None:
        user_id = uuid.UUID(session()["user_id"])
        ui.label("Step 1 of 2 · use pseudonymised codes only").style(f"color:{T['ink2']}")
        with ui.row().classes("w-full gap-6 items-start flex-wrap"):
            with ui.card().classes("mii-card p-6 w-[30rem] gap-3"):
                ui.label("Case details").classes("text-xl font-bold")
                code = ui.input(
                    "Patient code", placeholder="PT-2026-0187",
                    validation=lambda v: _code_problem(v),
                ).props("outlined").classes("w-full")  # fmt: skip
                ui.label("Format PT-YYYY-NNNN. Names and PhilHealth numbers are blocked.").classes("text-sm").style(
                    f"color:{T['ink2']}"
                )
                year = (
                    ui.number("Birth year", format="%d", min=1900, max=date.today().year)
                    .props("outlined")
                    .classes("w-40")
                )
                exam = ui.input("Exam date", value=date.today().isoformat()).props('outlined type="date"')
                facility = ui.input("Referring clinic or screening site").props("outlined").classes("w-full")
                ui.label("Breast density (optional)").classes("font-bold")
                density = ui.toggle([*DENSITIES, "Unknown"], value="Unknown")
                error = ui.label("").props('role="alert"').style(f"color:{T['high']}")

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

                ui.button("Create case and add images", on_click=create).classes("w-full mt-2")
            with ui.card().classes("mii-card p-6 grow gap-2"):
                ui.label("Your recent cases").classes("text-xl font-bold")
                with session_scope() as db:
                    cases = [(c.case_id, c.case_code, c.exam_date, Status(c.status)) for c in recent_cases(db, user_id)]
                if not cases:
                    ui.label("None yet.").style(f"color:{T['ink3']}")
                for cid, ccode, cdate, status in cases:
                    with ui.row().classes("items-center gap-4"):
                        ui.link(ccode, f"/cases/{cid}/images").classes("font-bold w-24")
                        ui.label(cdate.isoformat()).classes("w-28")
                        ui.label(STATUS_TEXT[status]).style(f"color:{T['ink2']}")

    @ui.page("/cases/{case_id}/images", title="MII · Case images")
    def case_images_page(case_id: str) -> Any:
        if (refused := guard(Screen.REGISTER_CASE)) is not None:
            return refused
        user_id = session()["user_id"]
        with session_scope() as db:
            case = get_case(db, case_id)
            if case is not None:
                audit.record(db, Action.VIEW, user_id=uuid.UUID(user_id), entity="case", entity_id=case.case_code)
                case_code = case.case_code
        if case is None:
            shell("Case not found")
            ui.label("This case does not exist. Go back to New case.").classes("mii-card p-6")
            return None
        shell(f"Case {case_code}")
        _render_case(case_id, user_id)
        return None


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
            model = ", ".join(sorted({r.model_version_id for r in analysis.results(db, case.case_id)}))
            info = (
                f"{patient.pseudonym_code if patient else ''} · age group "
                f"{age_group(patient.birth_year, case.exam_date.year) if patient else ''} · exam {case.exam_date} · "
                f"{case.facility} · density {case.density or 'unknown'}"
            )
        editable = status in EDITABLE
        ui.label(info).style(f"color:{T['ink2']}")
        with ui.row().classes("items-center gap-3"):
            colour = {
                Status.READY: "pine",
                Status.COMPLETED: "pine",
                Status.REVIEWED: "pine",
                Status.FAILED: "high",
            }.get(status, "mid")
            ui.label(STATUS_TEXT[status]).classes("font-bold").style(f"color:{T[colour]}")
            for lat in Laterality:
                ui.label(f"{BREAST[lat]}: {ready.breasts[lat]}").classes("text-sm px-3 py-1 rounded-full").style(
                    f"background:{T['pine_s'] if ready.breasts[lat] == 'two views' else T['mid_s']}"
                )
        with ui.grid(columns=2).classes("gap-4 w-full max-w-4xl"):
            for lat, view in SLOTS:
                _slot(case_id, user_id, lat, view, images.get((lat, view)), editable, body.refresh)
        if editable:
            for reason in ready.reasons:
                ui.label(reason).style(f"color:{T['mid']}")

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
            body.refresh()

        with ui.row().classes("items-center gap-4"):
            if status in (Status.DRAFT, Status.READY):
                button = ui.button("Run analysis", on_click=run_analysis)
                if status is not Status.READY:
                    button.props("disable")
                ui.label("Images save as you upload them. Run analysis when every view you have is uploaded.").classes(
                    "text-sm"
                ).style(f"color:{T['ink3']}")
            elif status in (Status.QUEUED, Status.ANALYSING):
                ui.spinner(size="md").style(f"color:{T['pine']}")
                ui.label("Analysing each breast. This takes under a minute; you can leave this page.").props(
                    'role="status"'
                )
                ui.timer(3, body.refresh, once=True)
                if error:
                    ui.label(f"Retrying after: {error}").classes("text-sm").style(f"color:{T['mid']}")
            elif status in (Status.COMPLETED, Status.REVIEWED):
                ui.icon("check_circle").style(f"color:{T['pine']}")
                ui.label(f"Analysis completed with {model}. The case is on the radiologist's worklist.").props(
                    'role="status"'
                )
            elif status is Status.FAILED:
                ui.label(f"Analysis failed after {MAX_RETRIES} retries: {error}").props('role="alert"').style(
                    f"color:{T['high']}"
                )
                ui.button("Try again", on_click=run_analysis)

    ui.label("Mammograms: CC + MLO of each breast, scored together. DICOM, PNG or JPEG, up to 50 MB.").style(
        f"color:{T['ink2']}"
    )
    body()


def _slot(
    case_id: str, user_id: str, lat: Laterality, view: View, image: Any, editable: bool, refresh: Callable[[], None]
) -> None:
    label = slot_label(lat, view)

    async def on_upload(e: events.UploadEventArguments) -> None:
        data = await e.file.read()
        ok, message = await run.io_bound(_store_upload, case_id, data, lat, view, user_id)
        ui.notify(message, type="positive" if ok else "warning", multi_line=True)
        refresh()

    def on_remove() -> None:
        with session_scope() as db:
            case = get_case(db, case_id)
            if case is not None:
                remove_image(db, image_store(), case, lat, view, by=uuid.UUID(user_id))
        refresh()

    with ui.card().classes("mii-card p-4 gap-2"):
        with ui.row().classes("items-center justify-between w-full"):
            ui.label(label).classes("font-bold text-lg")
            if image is not None:
                ok = image.check_passed
                ui.icon("check_circle" if ok else "error").style(f"color:{T['pine'] if ok else T['high']}")
        if image is not None:
            ui.label(f"{image.file_kind.upper()} · {image.width} x {image.height} px").classes("text-sm")
            ui.label(image.check_message).classes("text-sm").style(
                f"color:{T['ink2'] if image.check_passed else T['high']}"
            )
        if editable:
            ui.upload(
                label=f"{'Replace' if image else 'Add'} {label}", auto_upload=True, max_file_size=MAX_UPLOAD_BYTES,
                on_upload=on_upload,
                on_rejected=lambda: ui.notify("Upload failed: the file is larger than 50 MB.", type="warning"),
            ).props("flat bordered").classes("w-full").mark(f"upload-{label}")  # fmt: skip
            if image is not None:
                ui.button(f"Remove {label}", on_click=on_remove).props("flat")
