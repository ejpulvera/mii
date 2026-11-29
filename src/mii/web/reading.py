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
from mii.web import layout, shortcuts
from mii.web.components import TIER_COLOUR, kbd_html, probability_bar_html, tier_icon_svg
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
    guard: Callable[[Screen], Any], shell: Callable[..., Any], session: Callable[[], dict[str, Any]]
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
            shell("Case result", "", Screen.WORKLIST)
            ui.label("This case has no result to read. Go back to the worklist.").classes("mii-card p-6")
            return None
        shell("Case result", "", Screen.WORKLIST)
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
        self.birads: str | None = None  # the reader's BI-RADS category, needed for accept and override

    # ---------------------------------------------------------------- layout (wireframes W5, W5b)
    def render(self) -> None:
        pos, total, self.prev, self.next = _queue(self.case_id)
        where = f"Case {pos} of {total} on the worklist" if pos else "Not on the awaiting-read list"
        layout.set_sub(f"{where} · J / K to move between cases")
        with layout.actions():
            ui.button("Back to worklist", icon="arrow_back", on_click=lambda: ui.navigate.to("/worklist")).classes(
                "mii-quiet mii-small"
            )
        with ui.element("div").classes("mii-read"):
            self.viewer_area = ui.element("div").classes("min-w-0")
            self.panel_area = ui.element("div").classes("min-w-0")
        self.draw()
        shortcuts.on_key(self.on_key)
        if not self.revealed:
            self.countdown = ui.timer(1, self.tick)

    def draw(self) -> None:
        self.viewer_area.clear()
        with self.viewer_area:
            self.viewer()
        self.draw_panel()

    def draw_panel(self) -> None:
        self.panel_area.clear()
        with self.panel_area:
            self.panel()

    def viewer(self) -> None:
        with ui.element("div").classes("mii-viewer").props('role="region" aria-label="Mammogram viewer"'):
            with ui.element("div").classes("mii-thumbs"):
                for i, s in enumerate(self.slots):
                    img = self.images[s]
                    on = s == self.slot
                    with (
                        ui.element("button")
                        .classes("mii-thumb" + (" on" if on else ""))
                        .props(
                            f'type="button" aria-label="View {i + 1}: {slot_label(*s)}" '
                            f'aria-pressed="{str(on).lower()}"'
                        )
                        .on("click", lambda _=None, s=s: self.show(s))
                        .mark(f"thumb-{slot_label(*s)}")
                    ):
                        ui.html(
                            f'<img src="/media/images/{img.image_id}.png" alt="" loading="lazy">'
                            f'<span class="tag">{slot_label(*s)}</span>'
                        ).style("display:contents")
            with ui.element("div").classes("mii-main"):
                if self.slot is None:
                    ui.label("No images.").style(f"color:{T['view_text']}")
                    return
                img = self.images[self.slot]
                show_heat = self.heat_on and self.revealed
                with ui.element("div").classes("mii-stage").mark("main-image"):
                    ui.html(f'<span class="tag">{slot_label(*self.slot)}</span>')
                    self.frame = ui.element("div").classes("frame").style(self._frame_style())
                    with self.frame:
                        ui.element("img").props(
                            f'src="/media/images/{img.image_id}.png" alt="{slot_label(*self.slot)} mammogram"'
                        )
                        self.heat = (
                            ui.element("img")
                            .classes("heat")
                            .props(f'src="/media/heatmaps/{img.image_id}.png" alt="heat-map overlay"')
                            .style(f"opacity:{self.opacity if show_heat else 0}")
                        )
                with ui.element("div").classes("mii-bar").props('role="toolbar" aria-label="Viewer controls"'):
                    self.heat_btn = (
                        ui.element("button")
                        .classes("k")
                        .props(
                            f'type="button" aria-pressed="{str(show_heat).lower()}"'
                            + ("" if self.revealed else " disabled")
                        )
                        .on("click", lambda: self.set_heat(not self.heat_on))
                        .mark("heat-toggle")
                    )
                    with self.heat_btn:
                        self.heat_text = ui.html(self._heat_label(show_heat)).style("display:contents")
                    with ui.element("span").classes("k"):
                        ui.button("−", on_click=lambda: self.set_zoom(-0.5)).props(
                            'flat dense round aria-label="Zoom out"'
                        ).classes("mii-kbd dark").style("min-height:24px;padding:0 7px").mark("zoom-out")
                        ui.button("+", on_click=lambda: self.set_zoom(0.5)).props(
                            'flat dense round aria-label="Zoom in"'
                        ).classes("mii-kbd dark").style("min-height:24px;padding:0 7px").mark("zoom-in")
                        self.zoom_label = ui.label(f"{self.zoom:.1f}×").mark("zoom-level")
                    ui.html(kbd_html("1–4", "views", dark=True)).style("display:contents")
                    ui.element("div").classes("grow")
                    if self.revealed:
                        with ui.element("span").classes("k").style("gap:12px"):
                            ui.label("Opacity")
                            ui.slider(
                                min=0.1, max=1.0, step=0.05, value=self.opacity,
                                on_change=lambda e: self.set_opacity(e.value),
                            ).props('dark dense color=grey-4 aria-label="Heat-map opacity"').style(
                                "width:84px"
                            ).mark("opacity")  # fmt: skip

    def _heat_label(self, on: bool) -> str:
        return kbd_html("H", f"Heat-map {'on' if on else 'off'}", dark=True)

    def _frame_style(self) -> str:
        return f"width:{self.zoom * 100:.0f}%;height:{self.zoom * 100:.0f}%"

    def panel(self) -> None:
        with layout.card("p-[30px] w-full flex flex-col gap-4 mii-fade"):
            ui.label(f"{self.case.case_code} · {self.patient_code}").classes("font-bold text-[15px] mii-muted")
            if not self.revealed:
                with ui.element("div").classes("mii-hidden").mark("hidden-result"):
                    ui.icon("visibility", size="34px").style(f"color:{T['ink2']}")
                    ui.label("Result hidden while you read").classes("text-[17px] font-bold mt-2")
                    ui.label(f"Read-then-reveal is on. Opens in {self.left} s.").classes("text-sm mii-muted")
                    ui.button("Reveal", on_click=self.reveal).classes("mii-quiet mt-3").style("min-width:160px").props(
                        'aria-keyshortcuts="R"'
                    ).mark("reveal")
                self.reveal_setting()
                return
            breast = self.slot[0].value if self.slot else None
            r = self.results.get(breast or "")
            if r is None:
                ui.label("This breast has no result.").classes("mii-muted")
            else:
                self.breast_result(r)
            for o in (x for lat, x in self.results.items() if lat != breast):
                ui.html(
                    f'<span class="text-[13px]" style="display:flex;gap:8px;align-items:center;color:{T["ink2"]}">'
                    f"{tier_icon_svg(o.tier, 11)}{SIDE[o.laterality].capitalize()}: {o.tier}, {o.probability_cal:.2f}"
                    " · the case takes the higher tier</span>"
                )
            if r is not None:
                feats = f" · {r.n_features} features" if r.n_features else ""
                lat = f" · {r.latency_s:.1f} s" if r.latency_s else ""
                with ui.row().classes("w-full justify-between items-center text-[13px] mii-faint"):
                    ui.label(f"Model {r.model_version_id}{feats}{lat}").mark("model-line")
                    ui.link("Model card", "/model").classes("font-bold no-underline")
            ui.label(HEATMAP_NOTE).classes("text-[13px] mii-muted")
            self.decision()
            self.reveal_setting()

    def breast_result(self, r: BreastResult) -> None:
        tier = Tier(r.tier)
        fg, bg = (T[k] for k in TIER_COLOUR[tier])
        with ui.element("div").classes("mii-tierbox").style(f"background:{bg};color:{fg}").mark("breast-result"):
            ui.html(f'<div class="name">{tier_icon_svg(tier, 24)}{tier.value} priority</div>')
            with ui.element("div").classes("num"):
                ui.label(f"{r.probability_cal:.2f}").classes("text-[44px] font-bold leading-none").mark("probability")
                with ui.column().classes("gap-1"):
                    views = f"{r.n_views} view{'s' if r.n_views != 1 else ''}"
                    ui.label(f"calibrated probability, {SIDE[r.laterality]}").classes("text-[13.5px]").style(
                        f"color:{T['ink']}"
                    ).mark("views-used")
                    ui.label(f"{views} · decision support, not a diagnosis").classes("text-[13px] mii-muted")
        t_low, t_high = self.thresholds
        ui.html(
            '<div style="padding-top:6px">'
            + probability_bar_html(r.probability_cal, t_low, t_high)
            + '<div style="position:relative;height:22px;margin-top:10px;font-size:12.5px">'
            f'<span style="position:absolute;left:0;color:{T["low"]};font-weight:700">Low</span>'
            f'<span style="position:absolute;left:{t_low * 100:.1f}%;transform:translateX(-50%);color:{T["ink2"]}">'
            f"{t_low:.3f}</span>"
            f'<span style="position:absolute;left:{t_high * 100:.1f}%;transform:translateX(-50%);color:{T["ink2"]}">'
            f"{t_high:.3f}</span>"
            f'<span style="position:absolute;right:0;color:{T["high"]};font-weight:700">High</span></div></div>'
        ).classes("w-full")
        with ui.column().classes("w-full gap-1 mt-1"):
            ui.label("Why this result").classes("mii-h3")
            ui.label(
                f"Share of the score by CNN ({SIDE[r.laterality]}, {'CC + MLO' if r.n_views == 2 else 'one view'})"
            ).classes("text-[13px] mii-muted")
        shares = sorted((r.contributions_json or {}).get("share", {}).items(), key=lambda kv: -kv[1])
        top = max((v for _, v in shares), default=1.0) or 1.0
        for name, v in shares:
            ui.html(
                f'<div class="mii-share"><span>{CNN_LABEL.get(name, name)}</span>'
                f'<div style="height:10px;border-radius:5px;background:{T["line"]}"><div style="height:10px;'
                f'border-radius:5px;background:{T["model"]};width:{v / top * 100:.1f}%"></div></div>'
                f'<b style="text-align:right">{v:.2f}</b></div>'
            ).classes("w-full").mark(f"share-{name}")

    def decision(self) -> None:
        report = ui.button("Generate report (PDF)", on_click=lambda: ui.navigate.to(f"/report/{self.case_id}")).classes(
            "mii-quiet w-full"
        )
        if self.review is not None:
            rv = self.review
            text = (
                "Accepted" if rv.decision == "accept" else f"Overridden from {rv.model_tier}"
            ) + f" · reader tier {rv.reader_tier}"
            with (
                ui.column()
                .classes("w-full gap-1 p-4")
                .style(f"background:{T['pine_s']};border-radius:18px")
                .mark("review-done")
            ):
                ui.label(text).classes("font-bold")
                if rv.birads:
                    ui.label(f"BI-RADS {BIRADS[rv.birads]}").classes("text-sm")
                if rv.override_reason:
                    ui.label(rv.override_reason).classes("text-sm mii-muted")
            report.move(target_index=-1)
            report.mark("open-report")
            return
        self.birads_select = (
            ui.select(BIRADS, label="Your BI-RADS category", value=self.birads, on_change=self._set_birads)
            .props('outlined stack-label options-dense hint="Needed to accept or override"')
            .classes("w-full mii-above")
            .mark("birads")
        )
        with ui.element("div").classes("grid grid-cols-2 gap-[14px] w-full mt-1"):
            self.accept_btn = ui.button(on_click=self.accept).props('aria-keyshortcuts="A"').mark("accept")
            if self.birads is None:
                self.accept_btn.props("disable")
            with self.accept_btn:
                ui.html('Accept tier <span class="mii-kbd" style="color:#fff;border-color:rgba(255,255,255,.6);'
                        'margin-left:12px">A</span>')  # fmt: skip
            with (
                ui.button(on_click=self.override_dialog)
                .props('aria-keyshortcuts="O"')
                .classes("mii-danger")
                .mark("override")
            ):
                ui.html(f'Override <span class="mii-kbd" style="color:{T["high"]};border-color:{T["high"]};'
                        'margin-left:12px">O</span>')  # fmt: skip
        report.move(target_index=-1)
        report.props("disable").tooltip("Accept or override the tier first")

    def _set_birads(self, e: Any) -> None:
        self.birads = e.value
        if e.value:
            self.accept_btn.props(remove="disable")
        else:
            self.accept_btn.props("disable")

    def reveal_setting(self) -> None:
        def save(e: Any) -> None:
            with session_scope() as db:
                user = db.get(User, self.user_id)
                if user is not None:
                    user.read_then_reveal = bool(e.value)
                    db.add(user)
            ui.notify("Read-then-reveal " + ("on: results stay hidden for 10 s on each case." if e.value else "off."))

        ui.switch("Read-then-reveal (my setting)", value=self.hide_first, on_change=save).classes(
            "text-[13px] mii-muted -ml-2"
        ).mark("reveal-setting")

    # ---------------------------------------------------------------- actions
    def show(self, slot: tuple[Laterality, View]) -> None:
        self.slot = slot
        self.zoom = 1.0
        self.draw()

    def set_heat(self, on: bool) -> None:
        """Changes the overlay in place, without redrawing the viewer."""
        if self.revealed and on != self.heat_on:
            self.heat_on = on
            if hasattr(self, "heat"):
                self.heat.style(f"opacity:{self.opacity if on else 0}")
                self.heat_btn.props(f'aria-pressed="{str(on).lower()}"')
                self.heat_text.set_content(self._heat_label(on))

    def set_opacity(self, value: float) -> None:
        if abs(value - self.opacity) > 1e-6:
            self.opacity = value
            if self.heat_on and hasattr(self, "heat"):
                self.heat.style(f"opacity:{value}")

    def set_zoom(self, step: float) -> None:
        self.zoom = min(4.0, max(1.0, self.zoom + step))
        if hasattr(self, "frame"):
            self.frame.style(self._frame_style())
            self.zoom_label.text = f"{self.zoom:.1f}×"

    def tick(self) -> None:
        self.left -= 1
        if self.left <= 0:
            self.reveal()
        else:
            self.draw_panel()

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
        if self.birads is None:  # A pressed before a category was chosen: open the list
            ui.notify("Choose your BI-RADS category first.", type="warning", position="top-right")
            self.birads_select.run_method("focus")
            self.birads_select.run_method("showPopup")
            return
        try:
            with session_scope() as db:
                case = get_case(db, self.case_id)
                assert case is not None
                review.accept(db, case, by=self.user_id, birads=self.birads)
        except review.ReviewError as exc:
            ui.notify(str(exc), type="warning")
            return
        ui.notify(
            f"{self.case.case_code}: tier {self.case.priority_tier} accepted · BI-RADS {self.birads}.", type="positive"
        )
        self._go_next()

    def override_dialog(self) -> None:
        if not self.revealed or self.review is not None:
            return
        model_tier = Tier(self.case.priority_tier or "Low")
        p = max((r.probability_cal for r in self.results.values() if r.tier == model_tier.value), default=0.0)
        state: dict[str, Any] = {"tier": None}
        with (
            ui.dialog() as dialog,
            ui.card()
            .classes("mii-card p-10 w-[600px] max-w-full gap-0")
            .style("border-radius:30px")
            .mark("override-dialog"),
        ):
            ui.label("Override tier").classes("text-[26px] font-bold").props('role="heading" aria-level="2"')
            ui.label(f"{self.case.case_code} · model suggested {model_tier.value} ({p:.2f})").classes("mii-muted mt-1")
            ui.label("Your tier").classes("mii-label mt-7 mb-3")
            tiers = (
                ui.toggle([t.value for t in Tier], on_change=lambda e: (state.update(tier=e.value), check()))
                .props("unelevated no-caps spread")
                .classes("mii-tiers w-full")
                .mark("override-tier")
            )
            birads = (
                ui.select(BIRADS, label="BI-RADS category", value=self.birads, on_change=lambda _: check())
                .props("outlined stack-label")
                .classes("w-full mii-above mt-6")
                .mark("override-birads")
            )
            reason = (
                ui.textarea("Reason (required)", on_change=lambda _: check())
                .props('outlined stack-label autogrow input-style="min-height:96px"')
                .classes("w-full mii-above mt-5")
                .mark("override-reason")
            )
            problems = ui.label("").classes("text-sm mt-2").props('role="alert"').style(f"color:{T['high']}")
            ui.label("Your override and reason are saved to the audit log.").classes("text-[13px] mii-muted mt-1")
            with ui.row().classes("w-full items-center gap-4 mt-8 no-wrap"):
                ui.label("Esc closes").classes("text-[13px] mii-faint grow")
                ui.button("Cancel", on_click=dialog.close).classes("mii-quiet").style("min-width:124px")
                save = ui.button("Save override").props("disable").style("min-width:180px").mark("save-override")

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

    def on_key(self, key: str) -> None:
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
        elif key == "?":
            shortcuts.show_help()
        elif key in ("+", "="):
            self.set_zoom(0.5)
        elif key == "-":
            self.set_zoom(-0.5)
        elif key in ("1", "2", "3", "4") and int(key) <= len(self.slots):
            self.show(self.slots[int(key) - 1])
