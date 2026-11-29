"""W8 Model card (FR-25): every role sees what the active model was trained on, how well it did and its limits."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from nicegui import ui

from mii.db.session import session_scope
from mii.domain.access import Screen
from mii.services import models_registry
from mii.web.components import probability_bar
from mii.web.theme import T


def _num(v: Any, fmt: str = "{:.3f}") -> str:
    return fmt.format(v) if isinstance(v, int | float) else "—"


def register_page(protected: Callable[[Screen, str], Callable[[Callable[[], None]], Any]]) -> None:
    @protected(Screen.MODEL_CARD, "Model card")
    def page() -> None:
        ui.label("What the model was trained on, how well it did, and where it should not be trusted").style(
            f"color:{T['ink2']}"
        )
        with session_scope() as db:
            mv = models_registry.active(db)
            data = (
                (
                    mv.model_version_id,
                    mv.t_low,
                    mv.t_high,
                    mv.deployed_at,
                    (mv.metrics_json or {}).get("model_card", {}),
                )
                if mv
                else None
            )
        if data is None:
            ui.label("No model version is active yet.").classes("mii-card p-6")
            return
        version, t_low, t_high, since, card = data
        method, test = card.get("method", {}), card.get("internal_test", {})
        with ui.row().classes("items-center gap-3"):
            ui.label(version).classes("text-2xl font-bold").style(f"color:{T['pine']}").mark("card-version")
            if since:
                ui.label(f"Active since {since:%d %b %Y}").classes("px-3 py-1 rounded-full text-sm").style(
                    f"background:{T['pine_s']}"
                )
        ui.label(card.get("intended_use", "")).classes("max-w-4xl")
        with ui.row().classes("w-full gap-5 items-start"):
            with ui.card().classes("mii-card p-6 gap-2 w-[30rem]"):
                ui.label("Method").classes("text-xl font-bold")
                kept = method.get("features_kept", {})
                for k, v in (
                    ("Unit", card.get("unit", "")),
                    ("Backbones", ", ".join(method.get("backbones", {}))),
                    ("Selection", method.get("feature_selection", "")),
                    (
                        "Fused features",
                        f"{sum(kept.values())} ({', '.join(f'{a} {n}' for a, n in kept.items())})" if kept else "",
                    ),
                    ("Classifier", method.get("classifier", "")),
                    ("Explanation", method.get("explanation", "")),
                    ("Training data", (card.get("training_data", {}) or {}).get("split", "")),
                ):
                    with ui.row().classes("w-full no-wrap gap-3"):
                        ui.label(k).classes("w-32 shrink-0 font-bold")
                        ui.label(str(v)).classes("text-sm")
            with ui.card().classes("mii-card p-6 gap-2 grow").mark("card-performance"):
                ui.label("Performance (breast level)").classes("text-xl font-bold")
                ci = test.get("ROC_AUC_95CI") or [None, None]
                ui.label(
                    f"Internal test: ROC-AUC {_num(test.get('ROC_AUC'))} (95% CI {_num(ci[0])}–{_num(ci[1])}) · "
                    f"sensitivity {_num(test.get('Sensitivity'), '{:.2f}')} · specificity "
                    f"{_num(test.get('Specificity'), '{:.2f}')} · MCC {_num(test.get('MCC'), '{:.2f}')}"
                )
                ui.label(f"Calibration: Brier {_num(test.get('Brier'))} · ECE {_num(test.get('ECE'))}")
                for ext in card.get("external_validation", []):
                    ui.label(
                        f"External · {ext.get('Model', '')}: ROC-AUC {_num(ext.get('ROC_AUC'))}, "
                        f"{int(ext.get('Breasts', 0))} breasts"
                    ).classes("text-sm")
                for loc in card.get("heatmap_localisation", []):
                    hit = _num(loc.get("hit_rate"), "{:.0%}")
                    energy = _num(loc.get("energy / baseline"), "{:.1f}")
                    ui.label(
                        f"Heat-map vs outlines ({loc.get('malignant', '')}): hit rate {hit}, "
                        f"energy {energy}× the even-spread baseline"
                    ).classes("text-sm")
                ui.label("Triage thresholds").classes("text-lg font-bold mt-2")
                probability_bar(t_low, t_low, t_high)
                ui.label(
                    f"t_low {t_low:.3f} · t_high {t_high:.3f}. Changes need a second administrator's approval."
                ).classes("text-sm").mark("card-thresholds")
        with ui.card().classes("mii-card p-6 gap-1 w-full").mark("card-limitations"):
            ui.label("Limitations").classes("text-xl font-bold")
            for item in card.get("limitations", []):
                ui.label(f"• {item}")
            ui.label("• Heat-maps show regions that influenced the score, not a lesion outline.")
            ui.label("• Not for diagnostic use. Every case still needs a radiologist read.")
