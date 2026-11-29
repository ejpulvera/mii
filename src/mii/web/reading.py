"""W5 / W5b / W6: the radiologist's result viewer, read-then-reveal and accept / override (FR-15 to FR-17)."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Any

from nicegui import ui

from mii.db.models import BreastResult, CaseImage, ExamCase, Patient, User
from mii.db.session import session_scope
from mii.domain.access import Screen
from mii.domain.audit import Action
from mii.domain.cases import Status
from mii.domain.images import SLOTS, Laterality, View, slot_label
from mii.domain.review import BIRADS, check_override
from mii.domain.triage import Tier
from mii.domain.worklist import filter_rows
from mii.services import analysis, audit, models_registry, review, worklist
from mii.services.cases import case_images, get_case
from mii.web.components import TIER_COLOUR, probability_bar, tier_icon_svg
from mii.web.theme import T

REVEAL_SECONDS = 10
HEATMAP_NOTE = "The heat-map shows the regions that most influenced the score. It is not an outline of a lesion."
SIDE = {"R": "right breast", "L": "left breast"}
CNN_LABEL = {"DenseNet121": "DenseNet121", "EfficientNetB3": "EfficientNet-B3", "ResNet50": "ResNet-50"}


def _queue(current: str) -> tuple[int, int, str | None, str | None]:
    """Position in the default worklist (awaiting read, ordered) and the previous / next case."""
    with session_scope() as db:
        ids = [r.case_id for r in filter_rows(worklist.rows(db))]
    if current not in ids:
        return 0, len(ids), None, ids[0] if ids else None
    i = ids.index(current)
    return i + 1, len(ids), ids[i - 1] if i > 0 else None, ids[i + 1] if i + 1 < len(ids) else None


def register_page(
    guard: Callable[[Screen], Any], shell: Callable[[str], None], session: Callable[[], dict[str, Any]]
) -> None:
    @ui.page("/read/{case_id}", title="MII · Case result")
    def read_case(case_id: str) -> Any:
        if (refused := guard(Screen.CASE_RESULT)) is not None:
            return refused
        user_id = uuid.UUID(session()["user_id"])
        with session_scope() as db:
            case = get_case(db, case_id)
            if case is None or case.status not in (Status.COMPLETED.value, Status.REVIEWED.value):
                code = None
            else:
                code = case.case_code
                audit.record(db, Action.VIEW, user_id=user_id, entity="case", entity_id=code, detail="result opened")
        if code is None:
            shell("Case result")
            ui.label("This case has no result to read. Go back to the worklist.").classes("mii-card p-6")
            return None
        shell("Case result")
        _Reader(case_id, user_id).render()
        return None


class _Reader:
    def __init__(self, case_id: str, user_id: uuid.UUID) -> None:
        self.case_id, self.user_id = case_id, user_id
        with session_scope() as db:
            case = get_case(db, case_id)
            assert case is not None
            self.case: ExamCase = case
            patient = db.get(Patient, case.patient_id)
            self.patient_code = patient.pseudonym_code if patient else ""
            imgs = {(Laterality(i.laterality), View(i.view)): i for i in case_images(db, case.case_id)}
            self.images: dict[tuple[Laterality, View], CaseImage] = imgs
            self.results: dict[str, BreastResult] = {r.laterality: r for r in analysis.results(db, case.case_id)}
            user = db.get(User, user_id)
            self.hide_first = bool(user and user.read_then_reveal)
            self.review = review.get_review(db, case.case_id)
            mv = models_registry.active(db)
            self.thresholds = (mv.t_low, mv.t_high) if mv else (0.165, 0.504)
        self.slots = [s for s in SLOTS if s in self.images]
        # open on the breast that set the case tier
        top = next((lat for lat, r in self.results.items() if r.tier == self.case.priority_tier), None)
        self.slot = next((s for s in self.slots if s[0].value == top), self.slots[0] if self.slots else None)
        self.revealed = not self.hide_first or self.review is not None
        self.heat_on = True
        self.opacity = 0.55
        self.zoom = 1.0
        self.left = REVEAL_SECONDS

    # ---------------------------------------------------------------- layout
    def render(self) -> None:
        pos, total, self.prev, self.next = _queue(self.case_id)
        where = f"Case {pos} of {total} on the worklist" if pos else "Not on the awaiting-read list"
        ui.label(f"{where} · J / K to move between cases").style(f"color:{T['ink2']}")
        with ui.row().classes("w-full gap-5 items-start no-wrap"):
            with ui.element("div").classes("grow"):
                self.viewer_area = ui.element("div").classes("w-full")
            with ui.element("div").classes("w-[26rem] shrink-0"):
                self.panel_area = ui.element("div").classes("w-full")
        self.draw()
        ui.keyboard(on_key=self.on_key)
        if not self.revealed:
            self.countdown = ui.timer(1, self.tick)

    def draw(self) -> None:
        self.viewer_area.clear()
        with self.viewer_area:
            self.viewer()
        self.panel_area.clear()
        with self.panel_area:
            self.panel()

    def viewer(self) -> None:
        with ui.element("div").classes("mii-viewer p-4 w-full").style("min-height:78vh"):
            with ui.row().classes("w-full no-wrap gap-4 items-start"):
                with ui.column().classes("gap-3 shrink-0"):
                    for i, s in enumerate(self.slots):
                        img = self.images[s]
                        on = s == self.slot
                        with (
                            ui.element("div")
                            .classes("cursor-pointer")
                            .style(
                                f"border:2px solid {'#D7DBDE' if on else 'transparent'};border-radius:14px;padding:2px"
                            )
                            .on("click", lambda _=None, s=s: self.show(s))
                            .mark(f"thumb-{slot_label(*s)}")
                        ):
                            ui.html(
                                f'<img src="/media/images/{img.image_id}.png" alt="{slot_label(*s)}" '
                                f'style="width:84px;height:104px;object-fit:contain;border-radius:10px;display:block">'
                            )
                            ui.label(f"{i + 1} · {slot_label(*s)}").classes("text-xs text-center").style(
                                f"color:{T['view_text']}"
                            )
                with ui.column().classes("grow gap-3"):
                    if self.slot is None:
                        ui.label("No images.").style(f"color:{T['view_text']}")
                        return
                    img = self.images[self.slot]
                    show_heat = self.heat_on and self.revealed
                    heat = (
                        f'<img src="/media/heatmaps/{img.image_id}.png" alt="heat-map" style="position:absolute;'
                        f'inset:0;width:100%;height:100%;object-fit:contain;opacity:{self.opacity}">'
                        if show_heat
                        else ""
                    )
                    ui.html(
                        f'<div style="overflow:auto;max-height:68vh;border-radius:18px">'
                        f'<div style="position:relative;width:{self.zoom * 100}%;margin:auto">'
                        f'<img src="/media/images/{img.image_id}.png" alt="{slot_label(*self.slot)} mammogram" '
                        f'style="display:block;width:100%;max-height:{68 * self.zoom}vh;object-fit:contain">'
                        f"{heat}</div></div>"
                    ).classes("w-full").mark("main-image")
                    with (
                        ui.row()
                        .classes("items-center gap-4 px-4 py-2 rounded-full")
                        .style(f"background:#1C2024;color:{T['view_text']}")
                    ):
                        ui.label(slot_label(*self.slot)).classes("font-bold")
                        sw = ui.switch("H  Heat-map", value=show_heat, on_change=lambda e: self.set_heat(e.value))
                        sw.props("dark color=orange" + ("" if self.revealed else " disable")).mark("heat-toggle")
                        ui.label("Opacity")
                        ui.slider(
                            min=0.1,
                            max=1.0,
                            step=0.05,
                            value=self.opacity,
                            on_change=lambda e: self.set_opacity(e.value),
                        ).props(
                            'dark color=orange aria-label="Heat-map opacity"' + ("" if show_heat else " disable")
                        ).classes("w-32").mark("opacity")
                        ui.button("−", on_click=lambda: self.set_zoom(-0.5)).props(
                            'flat dense color=white aria-label="Zoom out"'
                        ).mark("zoom-out")
                        ui.label(f"{self.zoom:.1f}×").mark("zoom-level")
                        ui.button("+", on_click=lambda: self.set_zoom(0.5)).props(
                            'flat dense color=white aria-label="Zoom in"'
                        ).mark("zoom-in")
                        ui.label("1–4 views").classes("text-xs")

    def panel(self) -> None:
        with ui.card().classes("mii-card p-6 w-full gap-3"):
            ui.label(f"{self.case.case_code} · {self.patient_code}").classes("font-bold").style(f"color:{T['ink2']}")
            if not self.revealed:
                with (
                    ui.column()
                    .classes("w-full items-center gap-2 p-6")
                    .style(f"border:1.5px dashed {T['line']};border-radius:24px;background:{T['canvas']}")
                    .mark("hidden-result")
                ):
                    ui.label("Result hidden while you read").classes("text-lg font-bold")
                    ui.label(f"Read-then-reveal is on. Opens in {self.left} s.").style(f"color:{T['ink2']}")
                    ui.button("Reveal (R)", on_click=self.reveal).props("outline")
                self.reveal_setting()
                return
            breast = self.slot[0].value if self.slot else None
            r = self.results.get(breast or "")
            if r is None:
                ui.label("This breast has no result.").style(f"color:{T['ink2']}")
            else:
                self.breast_result(r)
            others = [x for lat, x in self.results.items() if lat != breast]
            for o in others:
                ui.html(
                    f'<span class="text-sm" style="display:flex;gap:6px;align-items:center;color:{T["ink2"]}">'
                    f"{tier_icon_svg(o.tier, 10)}{SIDE[o.laterality].capitalize()}: {o.tier}, {o.probability_cal:.2f}"
                    f" · the case takes the higher tier</span>"
                )
            if r is not None:
                feats = f" · {r.n_features} features" if r.n_features else ""
                lat = f" · {r.latency_s:.1f} s" if r.latency_s else ""
                with ui.row().classes("w-full justify-between text-sm").style(f"color:{T['ink3']}"):
                    ui.label(f"Model {r.model_version_id}{feats}{lat}").mark("model-line")
                    ui.link("Model card", "/model").style(f"color:{T['pine']}")
            ui.label(HEATMAP_NOTE).classes("text-sm").style(f"color:{T['ink2']}")
            self.decision()
            self.reveal_setting()

    def breast_result(self, r: BreastResult) -> None:
        tier = Tier(r.tier)
        fg, bg = (T[k] for k in TIER_COLOUR[tier])
        with ui.column().classes("w-full gap-1 p-4").style(f"background:{bg};border-radius:24px").mark("breast-result"):
            ui.html(
                f'<span style="display:flex;gap:10px;align-items:center;font-size:1.5rem;font-weight:700;'
                f'color:{fg}">{tier_icon_svg(tier, 22)}{tier.value} priority</span>'
            )
            with ui.row().classes("items-end gap-4"):
                ui.label(f"{r.probability_cal:.2f}").classes("text-5xl font-bold").style(f"color:{fg}").mark(
                    "probability"
                )
                with ui.column().classes("gap-0"):
                    views = f"{r.n_views} view{'s' if r.n_views != 1 else ''}"
                    ui.label(f"calibrated probability, {SIDE[r.laterality]} · {views}").mark("views-used")
                    ui.label("decision support, not a diagnosis").classes("text-sm").style(f"color:{T['ink2']}")
        probability_bar(r.probability_cal, *self.thresholds)
        t_low, t_high = self.thresholds
        with ui.row().classes("w-full justify-between text-xs").style(f"color:{T['ink2']}"):
            ui.label("Low").style(f"color:{T['low']};font-weight:700")
            ui.label(f"t_low {t_low:.3f}")
            ui.label(f"t_high {t_high:.3f}")
            ui.label("High").style(f"color:{T['high']};font-weight:700")
        ui.label("Why this result").classes("text-lg font-bold mt-2")
        ui.label(
            f"Share of the score by CNN ({SIDE[r.laterality]}, {'CC + MLO' if r.n_views == 2 else 'one view'})"
        ).classes("text-sm").style(f"color:{T['ink2']}")
        shares = sorted((r.contributions_json or {}).get("share", {}).items(), key=lambda kv: -kv[1])
        top = max((v for _, v in shares), default=1.0) or 1.0
        for name, v in shares:
            with ui.row().classes("w-full items-center no-wrap gap-3").mark(f"share-{name}"):
                ui.label(CNN_LABEL.get(name, name)).classes("w-36")
                ui.html(
                    f'<div style="height:10px;border-radius:5px;background:{T["line"]};width:100%">'
                    f'<div style="height:10px;border-radius:5px;background:#5A4E8C;width:{v / top * 100:.1f}%">'
                    "</div></div>"
                ).classes("grow")
                ui.label(f"{v:.2f}").classes("w-10 text-right font-bold")

    def decision(self) -> None:
        if self.review is not None:
            rv = self.review
            text = (
                "Accepted" if rv.decision == "accept" else f"Overridden from {rv.model_tier}"
            ) + f" · reader tier {rv.reader_tier}"
            with (
                ui.column()
                .classes("w-full gap-1 p-3")
                .style(f"background:{T['pine_s']};border-radius:18px")
                .mark("review-done")
            ):
                ui.label(text).classes("font-bold")
                if rv.birads:
                    ui.label(f"BI-RADS {BIRADS[rv.birads]}")
                if rv.override_reason:
                    ui.label(rv.override_reason).classes("text-sm")
            ui.button("Report (PDF)", on_click=lambda: ui.navigate.to(f"/report/{self.case_id}")).props(
                "outline"
            ).classes("w-full").mark("open-report")
            return
        with ui.row().classes("w-full gap-3 no-wrap"):
            ui.button("Accept tier (A)", on_click=self.accept).classes("grow").mark("accept")
            ui.button("Override (O)", on_click=self.override_dialog).props("outline color=negative").classes(
                "grow"
            ).mark("override")
        ui.label("Then sign the report from the case history or by opening this case again.").classes("text-xs").style(
            f"color:{T['ink3']}"
        )

    def reveal_setting(self) -> None:
        def save(e: Any) -> None:
            with session_scope() as db:
                user = db.get(User, self.user_id)
                if user is not None:
                    user.read_then_reveal = bool(e.value)
                    db.add(user)
            ui.notify("Read-then-reveal " + ("on: results stay hidden for 10 s on each case." if e.value else "off."))

        ui.switch("Read-then-reveal (my setting)", value=self.hide_first, on_change=save).classes("text-sm").mark(
            "reveal-setting"
        )

    # ---------------------------------------------------------------- actions
    def show(self, slot: tuple[Laterality, View]) -> None:
        self.slot = slot
        self.zoom = 1.0
        self.draw()

    def set_heat(self, on: bool) -> None:
        if self.revealed and on != self.heat_on:
            self.heat_on = on
            self.draw()

    def set_opacity(self, value: float) -> None:
        if abs(value - self.opacity) > 1e-6:
            self.opacity = value
            self.draw()

    def set_zoom(self, step: float) -> None:
        self.zoom = min(4.0, max(1.0, self.zoom + step))
        self.draw()

    def tick(self) -> None:
        self.left -= 1
        if self.left <= 0:
            self.reveal()
        else:
            self.draw()

    def reveal(self) -> None:
        if not self.revealed:
            self.revealed = True
            if hasattr(self, "countdown"):
                self.countdown.cancel()
            self.draw()

    def _go_next(self) -> None:
        ui.navigate.to(f"/read/{self.next}" if self.next else "/worklist")

    def accept(self) -> None:
        if not self.revealed or self.review is not None:
            return
        try:
            with session_scope() as db:
                case = get_case(db, self.case_id)
                assert case is not None
                review.accept(db, case, by=self.user_id)
        except review.ReviewError as exc:
            ui.notify(str(exc), type="warning")
            return
        ui.notify(f"{self.case.case_code}: tier {self.case.priority_tier} accepted.", type="positive")
        self._go_next()

    def override_dialog(self) -> None:
        if not self.revealed or self.review is not None:
            return
        model_tier = Tier(self.case.priority_tier or "Low")
        p = max((r.probability_cal for r in self.results.values() if r.tier == model_tier.value), default=0.0)
        state: dict[str, Any] = {"tier": None}
        with ui.dialog() as dialog, ui.card().classes("mii-card p-8 w-[36rem] gap-3").mark("override-dialog"):
            ui.label("Override tier").classes("text-2xl font-bold")
            ui.label(f"{self.case.case_code} · model suggested {model_tier.value} ({p:.2f})").style(
                f"color:{T['ink2']}"
            )
            ui.label("Your tier").classes("font-bold")
            tiers = ui.toggle([t.value for t in Tier], on_change=lambda e: (state.update(tier=e.value), check())).mark(
                "override-tier"
            )
            birads = (
                ui.select(BIRADS, label="BI-RADS category", on_change=lambda _: check())
                .props("outlined")
                .classes("w-full")
                .mark("override-birads")
            )
            reason = (
                ui.textarea("Reason (required)", on_change=lambda _: check())
                .props("outlined")
                .classes("w-full")
                .mark("override-reason")
            )
            problems = ui.label("").classes("text-sm").props('role="alert"').style(f"color:{T['high']}")
            ui.label("Your override and reason are saved to the audit log.").classes("text-sm").style(
                f"color:{T['ink2']}"
            )
            with ui.row().classes("w-full justify-end gap-3"):
                ui.button("Cancel", on_click=dialog.close).props("flat")
                save = ui.button("Save override").props("disable").mark("save-override")

            def check() -> None:
                result = check_override(model_tier, state["tier"], birads.value, reason.value or "")
                problems.text = " ".join(result.problems) if (state["tier"] or birads.value or reason.value) else ""
                save.props(remove="disable") if result.ok else save.props("disable")

            async def do_save() -> None:
                result = check_override(model_tier, state["tier"], birads.value, reason.value or "")
                if not result.ok:
                    return
                confirmed = False
                if result.needs_confirmation:
                    with ui.dialog() as confirm, ui.card().classes("p-6 gap-3").mark("confirm-lower"):
                        ui.label("Lower a High case to Low?").classes("text-lg font-bold")
                        ui.label("The model rated this case High. Low cases are read last.")
                        with ui.row().classes("justify-end w-full"):
                            ui.button("Go back", on_click=lambda: confirm.submit(False)).props("flat")
                            ui.button("Yes, lower to Low", on_click=lambda: confirm.submit(True)).props(
                                "color=negative"
                            )
                    confirmed = bool(await confirm)
                    if not confirmed:
                        return
                try:
                    with session_scope() as db:
                        case = get_case(db, self.case_id)
                        assert case is not None
                        review.override(
                            db,
                            case,
                            by=self.user_id,
                            reader_tier=state["tier"],
                            birads=birads.value,
                            reason=reason.value or "",
                            confirmed=confirmed,
                        )
                except review.ReviewError as exc:
                    problems.text = str(exc)
                    return
                dialog.close()
                ui.notify(f"{self.case.case_code}: override to {state['tier']} saved.", type="positive")
                self._go_next()

            save.on_click(do_save)
            _ = tiers
        dialog.open()

    def on_key(self, e: Any) -> None:
        if not e.action.keydown:
            return
        key = str(e.key.name).lower()
        if key == "h":
            self.set_heat(not self.heat_on)
        elif key == "r":
            self.reveal()
        elif key == "a":
            self.accept()
        elif key == "o":
            self.override_dialog()
        elif key in ("j", "k"):
            target = self.next if key == "j" else self.prev
            if target:
                ui.navigate.to(f"/read/{target}")
        elif key in ("+", "="):
            self.set_zoom(0.5)
        elif key == "-":
            self.set_zoom(-0.5)
        elif key in ("1", "2", "3", "4") and int(key) <= len(self.slots):
            self.show(self.slots[int(key) - 1])
