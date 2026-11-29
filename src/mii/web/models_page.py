"""Model versions (FR-24): model developers validate the inference service's bundle, activate it, or roll back."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Any

from nicegui import run, ui

from mii import jobs
from mii.db.session import session_scope
from mii.domain.access import Screen
from mii.services import models_registry
from mii.services.inference_client import InferenceUnavailable
from mii.web import layout
from mii.web.components import status_pill
from mii.web.theme import T


def _validate_and_record(user_id: str) -> tuple[bool, str]:
    """Runs in a worker thread: the service re-scores its golden set (a few minutes on CPU)."""
    client = jobs.inference()
    try:
        info = client.model()
        report = client.validate()
    except (InferenceUnavailable, ValueError) as exc:
        return False, str(exc)
    with session_scope() as db:
        mv = models_registry.record_validation(db, info, report, by=uuid.UUID(user_id))
    worst = report.get("max_diff")
    if mv is None:
        return (
            False,
            f"Rejected: {info.get('model_version')} did not reproduce its golden set (largest difference {worst}).",
        )
    return True, f"{mv.model_version_id} passed (largest difference {worst}) and is now active."


def register_page(
    protected: Callable[..., Callable[[Callable[[], None]], Any]], session: Callable[[], dict[str, Any]]
) -> None:
    @protected(
        Screen.MODEL_ADMIN,
        "Model versions",
        "Validate the bundle the inference service runs, activate it, or roll back",
    )
    def models() -> None:
        user_id = session()["user_id"]

        @ui.refreshable
        def body() -> None:
            try:
                info: dict[str, Any] | None = jobs.inference().model()
                service_error = ""
            except (InferenceUnavailable, ValueError) as exc:
                info, service_error = None, str(exc)
            with session_scope() as db:
                versions = [
                    (v.model_version_id, v.bundle_sha256, v.t_low, v.t_high, v.validated_at, v.is_active,
                     (v.metrics_json or {}).get("golden_max_diff"))
                    for v in models_registry.all_versions(db)
                ]  # fmt: skip
            with layout.card("p-8 w-full flex flex-col gap-3 mii-fade"):
                ui.label("Inference service").classes("mii-h2")
                if info is None:
                    ui.label(f"Not reachable: {service_error}").style(f"color:{T['high']}")
                else:
                    th = info.get("thresholds", {})
                    ui.label(
                        f"Serving {info.get('model_version')} · bundle {str(info.get('bundle_sha256', ''))[:12]}… · "
                        f"t_low {th.get('t_low', 0):.3f}, t_high {th.get('t_high', 0):.3f}"
                    )
                    active = next((v for v in versions if v[5]), None)
                    if active and active[0] == info.get("model_version") and active[1] == info.get("bundle_sha256"):
                        ui.label("This bundle is validated and active. Analyses use it.").style(f"color:{T['pine']}")
                    else:
                        ui.label("This bundle is not the active validated version. Analyses are paused until it is "
                                 "validated, or the service is rolled back.").style(f"color:{T['high']}")  # fmt: skip

                async def validate() -> None:
                    spinner.set_visibility(True)
                    ok, message = await run.io_bound(_validate_and_record, user_id)
                    ui.notify(message, type="positive" if ok else "negative", multi_line=True, timeout=0)
                    body.refresh()

                with ui.row().classes("items-center gap-4 mt-2"):
                    ui.button("Validate and activate this bundle", on_click=validate).props(
                        "disable" if info is None else ""
                    )
                    spinner = ui.spinner(size="md")
                    spinner.set_visibility(False)
                ui.label(
                    "Scores the bundle's golden set through the service; every probability must match the "
                    "notebook within 0.0001. Takes a few minutes."
                ).classes("text-sm").style(f"color:{T['ink3']}")

            cols = "150px 140px 130px 150px 150px minmax(150px, 1fr)"
            with layout.card("p-8 w-full flex flex-col gap-2 mii-fade"):
                ui.label("Validated versions").classes("mii-h2 mb-2")
                with ui.element("div").classes("mii-table"):
                    layout.table_head(
                        cols, ["Version", "Bundle", "Thresholds", "Golden max diff", "Validated", ""], min_width=900
                    )
                    if not versions:
                        ui.label("None yet.").classes("mii-faint px-4 py-4")
                    for vid, sha, t_low, t_high, when, is_active, diff in versions:
                        with layout.table_row(cols, min_width=900, classes="sel" if is_active else ""):
                            ui.label(vid).classes("mii-cell-strong")
                            ui.label(f"{sha[:12]}…").classes("text-sm mii-muted")
                            ui.label(f"{t_low:.3f} / {t_high:.3f}")
                            ui.label(str(diff)).classes("text-sm")
                            ui.label(when.strftime("%d %b %Y %H:%M")).classes("text-sm mii-muted")
                            if is_active:
                                ui.html(status_pill("Active", "ok")).classes("justify-self-end")
                            else:

                                def make_active(v: str = vid) -> None:
                                    with session_scope() as db:
                                        models_registry.activate(db, v, by=uuid.UUID(user_id))
                                    ui.notify(f"{v} is active again. Point the inference service to {v} to finish.")
                                    body.refresh()

                                ui.button("Activate (rollback)", on_click=make_active).classes(
                                    "mii-quiet mii-small justify-self-end"
                                )
                ui.label("Rollback: run `az containerapp update -n mii-inference -g mii-rg --set-env-vars "
                         "MII_MODEL_VERSION=<previous>`, then activate that version here.").classes(
                    "text-sm"
                ).style(f"color:{T['ink3']}")  # fmt: skip

        body()
