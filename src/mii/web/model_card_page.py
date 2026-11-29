"""W8 Model card (FR-25): every role sees what the active model was trained on, how well it did and its limits."""

from __future__ import annotations

from collections.abc import Callable
from html import escape
from typing import Any

from nicegui import ui

from mii.db.session import session_scope
from mii.domain.access import Screen
from mii.domain.triage import Tier
from mii.services import models_registry
from mii.web import layout
from mii.web.components import TIER_COLOUR, status_pill, tier_icon_svg
from mii.web.theme import T


def _num(v: Any, fmt: str = "{:.3f}") -> str:
    return fmt.format(v) if isinstance(v, int | float) else "—"


METRICS = [("AUC", "ROC_AUC"), ("Sensitivity", "Sensitivity"), ("Specificity", "Specificity"), ("MCC", "MCC"),
           ("Brier", "Brier"), ("ECE", "ECE")]  # fmt: skip


def _short(v: Any) -> str:
    """.805 style, as in the wireframe; em dash when missing."""
    return f"{v:.3f}".lstrip("0") if isinstance(v, int | float) and 0 <= v < 1 else _num(v, "{:.2f}")


def register_page(protected: Callable[..., Callable[[Callable[[], None]], Any]]) -> None:
    @protected(
        Screen.MODEL_CARD,
        "Model card",
        "What the model was trained on, how well it did, and where it should not be trusted",
    )
    def page() -> None:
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
        kept = method.get("features_kept", {})
        with ui.element("div").classes("mii-split-even"):
            with layout.card("p-8 flex flex-col gap-4"):
                ui.label(version).classes("text-[24px] font-bold").mark("card-version")
                if since:
                    ui.html(status_pill(f"Active since {since:%d %b %Y}", "ok"))
                ui.label(card.get("intended_use", "")).classes("text-sm mii-muted")
                rows = [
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
                ]
                ui.html(
                    '<dl class="mii-kv">'
                    + "".join(f"<dt>{escape(k)}</dt><dd>{escape(str(v))}</dd>" for k, v in rows if v)
                    + "</dl>"
                ).classes("w-full mt-2")
            with layout.card("p-8 flex flex-col gap-3").mark("card-performance"):
                ui.label("Performance (breast level)").classes("mii-h3")
                ci = test.get("ROC_AUC_95CI") or [None, None]
                ui.label(f"Internal test AUC 95% CI {_num(ci[0])}–{_num(ci[1])}; scored once").classes(
                    "text-[13px] mii-muted"
                )
                cols = [("Internal test", test)] + [
                    (str(ext.get("Model", "External")).split("->")[-1].strip(), ext)
                    for ext in card.get("external_validation", [])
                ]
                grid = f"minmax(110px,1fr) repeat({len(cols)}, 110px)"
                html = [f'<div style="display:grid;grid-template-columns:{grid};gap:14px 8px;align-items:baseline">']
                html.append("<div></div>" + "".join(
                    f'<div style="text-align:right;font-size:12px;font-weight:700;color:{T["ink3"]}">{escape(n)}</div>'
                    for n, _ in cols
                ))  # fmt: skip
                for label, key in METRICS:
                    html.append(f'<div style="font-size:15px">{label}</div>' + "".join(
                        f'<div style="text-align:right;font-size:18px;font-weight:700">{_short(c.get(key))}</div>'
                        for _, c in cols
                    ))  # fmt: skip
                html.append("</div>")
                ui.html("".join(html)).classes("w-full mt-2")
                for loc in card.get("heatmap_localisation", []):
                    hit = _num(loc.get("hit_rate"), "{:.0%}")
                    energy = _num(loc.get("energy / baseline"), "{:.1f}")
                    ui.label(
                        f"Heat-map vs outlines ({loc.get('malignant', '')}): hit rate {hit}, "
                        f"energy {energy}× the even-spread baseline"
                    ).classes("text-[13px] mii-muted")
            with layout.card("p-8 flex flex-col gap-3"):
                ui.label("Triage thresholds").classes("mii-h3")
                ui.label(
                    "Set on calibration patients: the Low cut keeps sensitivity high; "
                    "the High cut keeps specificity high."
                ).classes("text-sm mii-muted")
                segs = [(T["low"], 0, t_low), (T["mid"], t_low, t_high), (T["high"], t_high, 1.0)]
                bar = "".join(
                    f'<div style="flex:{max(b - a, 0.0001):.4f};height:14px;background:{c};border-radius:7px"></div>'
                    for c, a, b in segs
                )
                legend = "".join(
                    f'<span style="position:absolute;left:{x * 100:.1f}%;transform:translateX(-50%);display:flex;'
                    f"align-items:center;gap:6px;color:{T[TIER_COLOUR[t][0]]};font-weight:700;font-size:13px;"
                    f'white-space:nowrap">{tier_icon_svg(t, 12)}{t.value}</span>'
                    for t, x in (
                        (Tier.LOW, t_low / 2),
                        (Tier.INTERMEDIATE, (t_low + t_high) / 2),
                        (Tier.HIGH, (t_high + 1) / 2),
                    )
                )
                cuts = "".join(
                    f'<b style="position:absolute;left:{x * 100:.1f}%;transform:translateX(-50%);font-size:16px">'
                    f"{x:.3f}</b>"
                    for x in (t_low, t_high)
                )
                ui.html(
                    f'<div style="display:flex;gap:3px;margin-top:26px">{bar}</div>'
                    f'<div style="position:relative;height:26px;margin-top:16px">{legend}</div>'
                    f'<div style="position:relative;height:26px;margin-top:10px">{cuts}</div>'
                ).classes("w-full px-6")
                ui.label(
                    f"t_low {t_low:.3f} · t_high {t_high:.3f}. Changes need a second administrator's approval."
                ).classes("text-[13px] mii-muted mt-4").mark("card-thresholds")
            with layout.card("p-8 flex flex-col gap-3").mark("card-limitations"):
                ui.label("Limitations").classes("mii-h3")
                items = [
                    *card.get("limitations", []),
                    "Heat-maps show regions that influenced the score, not a lesion outline.",
                    "Not for diagnostic use. Every case still needs a radiologist read.",
                ]
                ui.html(
                    '<ul style="display:flex;flex-direction:column;gap:12px;margin-top:6px">'
                    + "".join(
                        f'<li style="display:grid;grid-template-columns:22px 1fr;font-size:15px;line-height:1.45">'
                        f'<span class="mii-dot" style="background:{T["mid"]};margin-top:7px"></span>{escape(i)}</li>'
                        for i in items
                    )
                    + "</ul>"
                ).classes("w-full")
