"""Small style-guide pieces shared by pages: tier badges (word + shape + colour, never colour alone)."""

from __future__ import annotations

from nicegui import ui

from mii.domain.triage import Tier
from mii.web.theme import T

TIER_COLOUR = {Tier.HIGH: ("high", "high_s"), Tier.INTERMEDIATE: ("mid", "mid_s"), Tier.LOW: ("low", "low_s")}
_SHAPE = {  # SVG in a 12 x 12 box: High triangle, Intermediate diamond, Low circle (style guide rule 2)
    Tier.HIGH: '<path d="M6 1 L11.5 11 L0.5 11 Z"/>',
    Tier.INTERMEDIATE: '<path d="M6 0.5 L11.5 6 L6 11.5 L0.5 6 Z"/>',
    Tier.LOW: '<circle cx="6" cy="6" r="5.2"/>',
}


def tier_icon_svg(tier: Tier | str, size: int = 12) -> str:
    t = Tier(tier)
    colour = T[TIER_COLOUR[t][0]]
    return (
        f'<svg width="{size}" height="{size}" viewBox="0 0 12 12" fill="{colour}" aria-hidden="true">{_SHAPE[t]}</svg>'
    )


def tier_badge_html(tier: Tier | str, *, large: bool = False) -> str:
    t = Tier(tier)
    fg, bg = (T[k] for k in TIER_COLOUR[t])
    size, pad, text = (16, "6px 14px", "text-lg") if large else (11, "3px 11px", "text-sm")
    return (
        f'<span style="display:inline-flex;align-items:center;gap:7px;padding:{pad};border-radius:999px;'
        f'background:{bg};color:{fg};font-weight:700" class="{text}">{tier_icon_svg(t, size)}{t.value}</span>'
    )


def tier_badge(tier: Tier | str, *, large: bool = False) -> None:
    ui.html(tier_badge_html(tier, large=large))


def probability_bar_html(p: float, t_low: float, t_high: float, *, width: str = "100%") -> str:
    """Probability against the two thresholds; the number is always shown next to it (never the bar alone)."""
    marker = min(max(p, 0.0), 1.0) * 100
    tick = "position:absolute;top:-3px;width:2px;height:16px;background:" + T["ink2"]
    return (
        f'<div aria-hidden="true" style="position:relative;width:{width};height:10px;border-radius:5px;'
        f"background:linear-gradient(90deg,{T['low_s']} 0 {t_low * 100}%,{T['mid_s']} {t_low * 100}% {t_high * 100}%,"
        f'{T["high_s"]} {t_high * 100}% 100%)">'
        f'<div style="{tick};left:{t_low * 100}%"></div><div style="{tick};left:{t_high * 100}%"></div>'
        f'<div style="position:absolute;left:calc({marker}% - 7px);top:-2px;width:14px;height:14px;border-radius:7px;'
        f'background:{T["ink"]};border:2px solid #fff"></div></div>'
    )


def probability_bar(p: float, t_low: float, t_high: float, *, width: str = "100%") -> None:
    ui.html(probability_bar_html(p, t_low, t_high, width=width)).classes("w-full")
