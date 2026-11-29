"""Small style-guide pieces shared by pages, drawn as in the wireframes (m2kit.py): the M2 logo, navigation icons,
tier badges (word + shape + colour, never colour alone), the probability bar, keyboard chips."""

from __future__ import annotations

from html import escape

from nicegui import ui

from mii.domain.triage import Tier
from mii.web.theme import T

TIER_COLOUR = {Tier.HIGH: ("high", "high_s"), Tier.INTERMEDIATE: ("mid", "mid_s"), Tier.LOW: ("low", "low_s")}
_SHAPE = {  # SVG in a 12 x 12 box: High triangle, Intermediate diamond, Low circle (style guide rule 2)
    Tier.HIGH: '<path d="M6 1 L11.5 11 L0.5 11 Z"/>',
    Tier.INTERMEDIATE: '<path d="M6 0.5 L11.5 6 L6 11.5 L0.5 6 Z"/>',
    Tier.LOW: '<circle cx="6" cy="6" r="5.2"/>',
}


def tier_of(p: float, t_low: float, t_high: float) -> Tier:
    return Tier.HIGH if p >= t_high else Tier.LOW if p < t_low else Tier.INTERMEDIATE


def tier_icon_svg(tier: Tier | str, size: int = 12) -> str:
    t = Tier(tier)
    colour = T[TIER_COLOUR[t][0]]
    return (
        f'<svg width="{size}" height="{size}" viewBox="0 0 12 12" fill="{colour}" aria-hidden="true">{_SHAPE[t]}</svg>'
    )


def logo_svg(size: int = 42, dark: bool = False) -> str:
    """The M2 mark: a rounded pine tile with 'M' and a serifed Roman numeral II (m2kit.Canvas.logo)."""
    tile, ink = ("#FFFFFF", T["pine"]) if dark else (T["pine"], "#FFFFFF")
    s = 100
    lines = [
        f'<path d="M17,72 L17,28 L33,52 L49,28 L49,72" fill="none" stroke="{ink}" stroke-width="8.5" '
        'stroke-linecap="round" stroke-linejoin="round"/>',
        *(
            f'<line x1="{x}" y1="30" x2="{x}" y2="70" stroke="{ink}" stroke-width="7.5" stroke-linecap="round"/>'
            for x in (63, 79)
        ),
        f'<line x1="57" y1="28" x2="85" y2="28" stroke="{ink}" stroke-width="6" stroke-linecap="round"/>',
        f'<line x1="57" y1="72" x2="85" y2="72" stroke="{ink}" stroke-width="6" stroke-linecap="round"/>',
    ]
    return (
        f'<svg width="{size}" height="{size}" viewBox="0 0 {s} {s}" aria-hidden="true">'
        f'<rect width="{s}" height="{s}" rx="32" fill="{tile}"/>{"".join(lines)}</svg>'
    )


def nav_icon_svg(name: str, colour: str) -> str:
    """The sidebar icons of the wireframes, 24 x 24."""
    s = f'stroke="{colour}" stroke-width="2" fill="none" stroke-linecap="round" stroke-linejoin="round"'
    body = {
        "worklist": "".join(
            f'<line x1="8" y1="{6 + k * 6}" x2="20" y2="{6 + k * 6}" {s}/>'
            f'<circle cx="4" cy="{6 + k * 6}" r="1.4" fill="{colour}"/>'
            for k in range(3)
        ),
        "new": f'<circle cx="12" cy="12" r="9" {s}/><line x1="12" y1="7.5" x2="12" y2="16.5" {s}/>'
        f'<line x1="7.5" y1="12" x2="16.5" y2="12" {s}/>',
        "history": f'<circle cx="12" cy="12" r="9" {s}/><path d="M12,7 L12,12 L16,15" {s}/>',
        "card": f'<rect x="4" y="3" width="16" height="18" rx="4" {s}/><line x1="8" y1="9" x2="16" y2="9" {s}/>'
        f'<line x1="8" y1="14" x2="14" y2="14" {s}/>',
        "admin": f'<circle cx="12" cy="12" r="3.5" {s}/><circle cx="12" cy="12" r="9" {s} stroke-dasharray="4 3"/>',
        "models": f'<rect x="3" y="4" width="18" height="6" rx="2" {s}/>'
        f'<rect x="3" y="14" width="18" height="6" rx="2" {s}/>'
        f'<circle cx="7" cy="7" r="1" fill="{colour}"/><circle cx="7" cy="17" r="1" fill="{colour}"/>',
    }[name]
    return f'<svg width="24" height="24" viewBox="0 0 24 24" aria-hidden="true">{body}</svg>'


def tier_badge_html(tier: Tier | str, *, large: bool = False) -> str:
    t = Tier(tier)
    fg, bg = (T[k] for k in TIER_COLOUR[t])
    size, pad, text = (16, "6px 14px", "text-lg") if large else (11, "4px 12px", "text-sm")
    return (
        f'<span style="display:inline-flex;align-items:center;gap:7px;padding:{pad};border-radius:999px;'
        f'background:{bg};color:{fg};font-weight:700;white-space:nowrap" class="{text}">'
        f"{tier_icon_svg(t, size)}{t.value}</span>"
    )


def tier_badge(tier: Tier | str, *, large: bool = False) -> None:
    ui.html(tier_badge_html(tier, large=large))


def probability_bar_html(p: float, t_low: float, t_high: float, *, width: str = "100%", height: int = 10) -> str:
    """The wireframes' bar: filled to the probability in the tier's colour, ticks at both thresholds.
    The number is always shown next to it (never the bar alone)."""
    p = min(max(p, 0.0), 1.0)
    fill = T[TIER_COLOUR[tier_of(p, t_low, t_high)][0]]
    tick = f"position:absolute;top:-5px;width:2px;height:{height + 10}px;border-radius:1px;background:{T['ink2']}"
    return (
        f'<div aria-hidden="true" style="position:relative;width:{width};height:{height}px;'
        f'border-radius:{height / 2}px;background:{T["line"]}">'
        f'<div style="position:absolute;left:0;top:0;bottom:0;min-width:{height}px;width:{p * 100:.1f}%;'
        f'border-radius:{height / 2}px;background:{fill}"></div>'
        f'<div style="{tick};left:calc({t_low * 100:.1f}% - 1px)"></div>'
        f'<div style="{tick};left:calc({t_high * 100:.1f}% - 1px)"></div></div>'
    )


def probability_bar(p: float, t_low: float, t_high: float, *, width: str = "100%") -> None:
    ui.html(probability_bar_html(p, t_low, t_high, width=width)).classes("w-full")


def kbd_html(key: str, label: str = "", *, dark: bool = False) -> str:
    chip = f'<span class="mii-kbd{" dark" if dark else ""}">{escape(key)}</span>'
    return f'<span class="k">{chip}{escape(label)}</span>' if label else chip


def keys_hint(pairs: list[tuple[str, str]]) -> None:
    ui.html('<div class="mii-keys">' + "".join(kbd_html(k, v) for k, v in pairs) + "</div>")


def initials(name: str) -> str:
    parts = [p for p in name.replace(".", " ").split() if p and p[0].isalpha()]
    return "".join(p[0] for p in parts[-2:]).upper() or "?"


def status_pill(text: str, tone: str) -> str:
    """Active / Locked / Override pills of W7 and W9."""
    fg, bg = {
        "ok": (T["pine"], T["pine_s"]),
        "bad": (T["high"], T["high_s"]),
        "warn": (T["person"], T["dusk"]),
        "off": (T["ink2"], T["canvas"]),
    }[tone]
    return f'<span class="mii-pillstat" style="background:{bg};color:{fg}">{escape(text)}</span>'
