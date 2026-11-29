"""NiceGUI entry point: `python -m mii.web` (Heroku web process). Skeleton for Sprint 1."""

from nicegui import app, ui

from mii.domain.triage import Thresholds, Tier, assign_tier, worklist_key
from mii.web.theme import CSS, T

TH = Thresholds(0.165, 0.504)  # mii-cbis-3.0; read from GET /v1/model in production
DEMO = [("C-10442", 0.91), ("C-10441", 0.44), ("C-10440", 0.06)]
ICON = {Tier.HIGH: "warning", Tier.INTERMEDIATE: "change_history", Tier.LOW: "circle"}


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok"}


@ui.page("/")
def worklist() -> None:
    ui.add_css(CSS)
    ui.label("Triage worklist").classes("text-3xl font-bold")
    ui.label("Decision support only. The radiologist makes the final call.").style(f"color:{T['ink2']}")
    rows = sorted(((c, p, assign_tier(p, TH)) for c, p in DEMO), key=lambda r: worklist_key(r[2], r[1]))
    with ui.column().classes("mii-card p-6 w-full gap-2"):
        for case, p, tier in rows:
            with ui.row().classes("items-center gap-6"):
                ui.icon(ICON[tier]).style(f"color:{T[{'High': 'high', 'Intermediate': 'mid', 'Low': 'low'}[tier]]}")
                ui.label(tier.value).classes("w-32 font-bold")
                ui.label(case).classes("w-28")
                ui.label(f"{p:.2f}").classes("font-bold")
                ui.button("Open")
    ui.keyboard(on_key=lambda e: None)  # J/K/H/R/A/O shortcuts are added in Sprint 4


def main() -> None:
    import os

    ui.run(title="MII", port=int(os.environ.get("PORT", 8080)), reload=False, show=False, favicon="🩺")


if __name__ in {"__main__", "__mp_main__"}:
    main()
