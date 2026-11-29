"""MII style-guide tokens for NiceGUI (same values as m2kit.py used for the figures)."""

FONT = "'Atkinson Hyperlegible', Inter, Arial, sans-serif"
T = {
    "ink": "#1E2B33",
    "ink2": "#4A5862",
    "ink3": "#646F79",
    "canvas": "#F6F4F0",
    "surface": "#FFFFFF",
    "line": "#E3DED6",
    "pine": "#2F5D50",
    "pine_s": "#E2EDE8",
    "mint": "#C9EBDD",
    "glacier": "#CFE3F2",
    "lilac": "#DDD6F0",
    "dusk": "#F6DCCB",
    "high": "#B0412E",
    "high_s": "#F8E3DE",
    "mid": "#8A560C",
    "mid_s": "#F7EBD5",
    "low": "#3D6A93",
    "low_s": "#E1EBF4",
    "view_bg": "#111315",
    "view_text": "#D7DBDE",
}
CSS = f"""
@font-face {{ font-family: 'Atkinson Hyperlegible'; font-weight: 400; font-display: swap;
  src: url('/static/fonts/atkinson-hyperlegible-latin-400-normal.woff2') format('woff2'); }}
@font-face {{ font-family: 'Atkinson Hyperlegible'; font-weight: 700; font-display: swap;
  src: url('/static/fonts/atkinson-hyperlegible-latin-700-normal.woff2') format('woff2'); }}
body {{ font-family: {FONT}; color: {T["ink"]}; font-size: 16px;
  background: radial-gradient(40% 35% at 10% 5%, {T["mint"]}, transparent),
              radial-gradient(40% 30% at 95% 0%, {T["glacier"]}, transparent),
              radial-gradient(35% 30% at 85% 100%, {T["lilac"]}, transparent), {T["canvas"]}; }}
.mii-card {{ background: #fff; border-radius: 24px; box-shadow: 0 6px 18px rgba(30,43,51,.07); }}
.mii-viewer {{ background: {T["view_bg"]}; border-radius: 30px; }}  /* never tinted: style guide rule 3 */
a.nicegui-link {{ color: {T["pine"]}; }}  /* Quasar's default link blue is 3.7:1 on white */
.q-notification.text-dark {{ color: #fff !important; }}  /* warning toasts: white on the dark amber token */
.q-uploader__input {{ display: none !important; }}  /* the add button opens it; avoids a control inside a control */
.q-btn {{ border-radius: 999px; min-height: 48px; text-transform: none; font-weight: 700; }}
@media (prefers-reduced-motion: reduce) {{ * {{ transition: none !important; animation: none !important; }} }}
"""
