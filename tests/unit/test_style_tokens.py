"""TC-28: every text colour in the style guide meets WCAG 2.1 AA contrast (4.5:1) on the backgrounds it is used on."""

from __future__ import annotations

import pytest

from mii.web.theme import T


def luminance(hex_colour: str) -> float:
    def channel(c: int) -> float:
        s = c / 255
        return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4

    r, g, b = (int(hex_colour.lstrip("#")[i : i + 2], 16) for i in (0, 2, 4))
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def contrast(fg: str, bg: str) -> float:
    hi, lo = sorted((luminance(fg), luminance(bg)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


PAIRS = [
    ("ink", "canvas"), ("ink2", "canvas"), ("ink3", "canvas"),
    ("ink", "surface"), ("ink2", "surface"), ("ink3", "surface"),
    ("pine", "surface"), ("pine", "canvas"), ("pine", "pine_s"),
    ("high", "high_s"), ("mid", "mid_s"), ("low", "low_s"),
    ("high", "surface"), ("mid", "surface"), ("low", "surface"),
    ("view_text", "view_bg"),
    ("ink", "mint"), ("ink", "glacier"), ("ink", "lilac"),  # page background tints
]  # fmt: skip


@pytest.mark.parametrize(("fg", "bg"), PAIRS)
def test_text_tokens_meet_aa(fg: str, bg: str) -> None:
    assert contrast(T[fg], T[bg]) >= 4.5, f"{fg} on {bg}: {contrast(T[fg], T[bg]):.2f}:1"


def test_button_label_on_pine() -> None:
    assert contrast("#FFFFFF", T["pine"]) >= 4.5
