"""MII style-guide tokens for NiceGUI (same values as m2kit.py used for the figures)."""

FONT = "'Atkinson Hyperlegible', Inter, Arial, sans-serif"
T = {
    "ink": "#1E2B33",
    "ink2": "#4A5862",
    "ink3": "#646F79",
    "canvas": "#F6F4F0",
    "surface": "#FFFFFF",
    "line": "#E3DED6",
    "line2": "#CFC8BD",
    "pine": "#2F5D50",
    "pine_d": "#244A40",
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
    "view_panel": "#1C1F22",
    "view_line": "#2C3136",
    "view_text": "#D7DBDE",
    "person": "#8A4B2C",
    "model": "#5A4E8C",
}
CSS = f"""
@font-face {{ font-family: 'Atkinson Hyperlegible'; font-weight: 400; font-display: swap;
  src: url('/static/fonts/atkinson-hyperlegible-latin-400-normal.woff2') format('woff2'); }}
@font-face {{ font-family: 'Atkinson Hyperlegible'; font-weight: 700; font-display: swap;
  src: url('/static/fonts/atkinson-hyperlegible-latin-700-normal.woff2') format('woff2'); }}
body {{ font-family: {FONT}; color: {T["ink"]}; font-size: 16px; min-height: 100vh;
  background: radial-gradient(40% 35% at 10% 5%, {T["mint"]}, transparent),
              radial-gradient(40% 30% at 95% 0%, {T["glacier"]}, transparent),
              radial-gradient(35% 30% at 85% 100%, {T["lilac"]}, transparent),
              radial-gradient(25% 25% at 2% 100%, {T["dusk"]}, transparent), {T["canvas"]};
  background-attachment: fixed; }}
.mii-card {{ background: #fff; border-radius: 28px; box-shadow: 0 6px 18px rgba(30,43,51,.07); }}
.mii-glass {{ background: rgba(255,255,255,.82); border-radius: 26px; box-shadow: 0 6px 18px rgba(30,43,51,.07); }}
.mii-viewer {{ background: {T["view_bg"]}; border-radius: 30px; }}  /* never tinted: style guide rule 3 */
a.nicegui-link {{ color: {T["pine"]}; }}  /* Quasar's default link blue is 3.7:1 on white */
.q-notification.text-dark {{ color: #fff !important; }}  /* warning toasts: white on the dark amber token */
.q-uploader__input {{ display: none !important; }}  /* the add button opens it; avoids a control inside a control */
.q-btn {{ border-radius: 999px; min-height: 46px; text-transform: none; font-weight: 700; padding: 0 22px; }}
.q-btn.mii-quiet {{ background: #fff !important; color: {T["ink"]} !important; }}
.q-btn.mii-quiet::before {{ border: 1.3px solid {T["line2"]}; }}
.q-btn.mii-danger {{ background: #fff !important; color: {T["high"]} !important; }}
.q-btn.mii-danger::before {{ border: 1.6px solid {T["high"]}; }}
.q-btn.mii-small {{ min-height: 38px; padding: 0 16px; font-size: 14px; }}
.q-field--outlined .q-field__control {{ border-radius: 14px; background: #fff; }}
.q-field--outlined .q-field__control::before {{ border-color: {T["line2"]}; }}
/* wireframe form fields: the label sits above the box (still the field's own <label>, so it stays accessible) */
.mii-above.q-field {{ padding-top: 26px; }}
.mii-above .q-field__control {{ min-height: 50px; height: auto; }}
.mii-above .q-field__label {{ top: -26px !important; left: -12px !important; transform: none !important;
  font-size: 14px !important; font-weight: 700; color: {T["ink"]} !important; max-width: none; overflow: visible;
  letter-spacing: 0; }}
.mii-above.q-field--labeled .q-field__native, .mii-above.q-field--labeled .q-field__input,
.mii-above.q-field--labeled .q-field__prefix, .mii-above.q-field--labeled .q-field__suffix {{
  padding-top: 0 !important; padding-bottom: 0 !important; }}
.mii-above.q-field--labeled.q-textarea .q-field__native {{ padding-top: 12px !important; padding-bottom: 12px !important; }}
.mii-above .q-field__bottom {{ padding: 6px 0 0; font-size: 13px; color: {T["ink3"]}; }}
.mii-above .q-field__native, .mii-above .q-field__input {{ font-size: 16px; color: {T["ink"]}; }}
.mii-label {{ font-size: 14px; font-weight: 700; color: {T["ink"]}; }}
.mii-hint {{ font-size: 13px; color: {T["ink3"]}; }}
.mii-muted {{ color: {T["ink2"]}; }}
.mii-faint {{ color: {T["ink3"]}; }}
.mii-h2 {{ font-size: 20px; font-weight: 700; line-height: 1.25; }}
.mii-h3 {{ font-size: 17px; font-weight: 700; }}

/* ---- page frame (wireframe shell: floating sidebar + content) ---- */
.nicegui-content {{ max-width: 1520px; margin: 0 auto; padding: 32px 36px 28px 28px; gap: 0; }}
.mii-pagehead {{ display: flex; align-items: flex-start; justify-content: space-between; gap: 16px;
  flex-wrap: wrap; width: 100%; margin-bottom: 28px; }}
.mii-title {{ font-size: 30px; font-weight: 700; line-height: 1.15; letter-spacing: -.01em; }}
.mii-sub {{ font-size: 15px; color: {T["ink2"]}; margin-top: 6px; }}
.mii-stack {{ display: flex; flex-direction: column; gap: 20px; width: 100%; }}
.q-drawer {{ background: transparent !important; }}
.q-drawer__content {{ padding: 20px 0 20px 20px; overflow: hidden !important; }}
.q-drawer--mobile .q-drawer__content {{ padding: 12px; background: transparent; }}
.mii-side {{ background: rgba(255,255,255,.86); border-radius: 30px; box-shadow: 0 6px 18px rgba(30,43,51,.07);
  height: 100%; display: flex; flex-direction: column; padding: 26px 16px 18px; gap: 4px; }}
.mii-brand {{ display: flex; align-items: center; gap: 12px; padding: 0 8px 26px; text-decoration: none; }}
.mii-brand b {{ font-size: 22px; color: {T["ink"]}; display: block; line-height: 1.1; }}
.mii-brand small {{ font-size: 12px; color: {T["ink3"]}; }}
.mii-nav {{ display: flex; align-items: center; gap: 14px; height: 46px; padding: 0 14px 0 16px; border-radius: 23px;
  color: {T["ink"]}; text-decoration: none; font-size: 16px; margin-bottom: 10px; transition: background .15s; }}
.mii-nav:hover {{ background: {T["canvas"]}; }}
.mii-nav.on {{ background: {T["pine_s"]}; color: {T["pine_d"]}; font-weight: 700; }}
.mii-nav:focus-visible {{ outline: 3px solid {T["pine"]}; outline-offset: 2px; }}
.mii-navbadge {{ margin-left: auto; min-width: 32px; height: 22px; border-radius: 11px; padding: 0 8px;
  background: {T["high_s"]}; color: {T["high"]}; font-size: 13px; font-weight: 700;
  display: inline-flex; align-items: center; justify-content: center; }}
.mii-note {{ background: {T["canvas"]}; border-radius: 20px; padding: 14px 16px; font-size: 12.5px;
  color: {T["ink2"]}; line-height: 1.45; margin-top: auto; }}
.mii-avatar {{ width: 36px; height: 36px; border-radius: 50%; background: {T["dusk"]}; color: {T["person"]};
  font-size: 13px; font-weight: 700; display: inline-flex; align-items: center; justify-content: center;
  flex-shrink: 0; }}
.mii-topbar {{ display: none !important; }}
@media (max-width: 1023px) {{
  .mii-topbar {{ display: flex !important; }}
  .nicegui-content {{ padding: 20px 16px 24px; }}
}}

/* ---- W1 sign-in ---- */
.nicegui-content.mii-login {{ max-width: 1440px; padding: 0 48px; }}
.mii-login-grid {{ display: grid; grid-template-columns: minmax(0, 1fr) 480px; gap: 48px 80px; align-items: center;
  min-height: 100vh; padding: 64px 72px; width: 100%; position: relative; }}
.mii-login-word {{ font-size: 40px; font-weight: 700; color: {T["ink"]}; }}
.mii-login-h1 {{ font-size: 46px; font-weight: 700; line-height: 1.15; margin-top: 28px; max-width: 520px; }}
.mii-login-lead {{ font-size: 17px; color: {T["ink2"]}; line-height: 1.5; margin-top: 22px; max-width: 480px; }}
.mii-login-card {{ padding: 40px; background: rgba(255,255,255,.9); }}
.mii-login-foot {{ position: absolute; left: 72px; bottom: 56px; max-width: 500px; font-size: 13px; color: {T["ink2"]}; }}
@media (max-width: 1023px) {{
  .nicegui-content.mii-login {{ padding: 0 16px; }}
  .mii-login-grid {{ grid-template-columns: minmax(0, 1fr); padding: 40px 8px 120px; }}
  .mii-login-h1 {{ font-size: 34px; }}
  .mii-login-foot {{ left: 8px; bottom: 32px; }}
}}

/* ---- layouts that follow the wireframes, and stack on smaller screens ---- */
.mii-split {{ display: grid; grid-template-columns: minmax(0, 1fr) 400px; gap: 20px; width: 100%; align-items: start; }}
.mii-split-history {{ display: grid; grid-template-columns: minmax(0, 1fr) 316px; gap: 24px; width: 100%;
  align-items: start; }}
.mii-split-even {{ display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 24px; width: 100%;
  align-items: stretch; }}
.mii-split-form {{ display: grid; grid-template-columns: minmax(0, 500px) minmax(0, 1fr); gap: 24px; width: 100%;
  align-items: start; }}
.mii-split-report {{ display: grid; grid-template-columns: minmax(0, 1fr) 336px; gap: 24px; width: 100%;
  align-items: start; }}
.mii-stats {{ display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 18px; width: 100%; }}
@media (max-width: 1279px) {{
  .mii-split, .mii-split-history, .mii-split-form, .mii-split-report {{ grid-template-columns: minmax(0, 1fr); }}
  .mii-stats {{ grid-template-columns: repeat(2, minmax(0, 1fr)); }}
}}
@media (max-width: 1023px) {{ .mii-split-even {{ grid-template-columns: minmax(0, 1fr); }} }}
@media (max-width: 640px) {{
  .mii-stat {{ padding: 16px 18px 14px; }}
  .mii-stat .v b {{ font-size: 24px; }}
  .mii-title {{ font-size: 26px; }}
  .mii-viewer {{ grid-template-columns: minmax(0, 1fr); grid-template-rows: auto minmax(0, 1fr); height: 80vh; padding: 12px; }}
  .mii-thumbs {{ flex-direction: row; overflow-x: auto; }}
  .mii-thumb {{ width: 72px; height: 88px; }}
}}

/* ---- stat cards, filter chips, search pill ---- */
.mii-stat {{ padding: 24px 28px 20px; cursor: pointer; transition: box-shadow .15s, transform .15s; text-align: left;
  border: 0; font: inherit; color: inherit; }}
.mii-stat:hover, .mii-stat:focus-visible {{ box-shadow: 0 10px 26px rgba(30,43,51,.12); transform: translateY(-1px); }}
.mii-stat:focus-visible {{ outline: 3px solid {T["pine"]}; outline-offset: 2px; }}
.mii-stat .k {{ display: flex; align-items: center; gap: 10px; font-size: 16px; font-weight: 700; }}
.mii-stat .v {{ display: flex; align-items: baseline; gap: 12px; margin-top: 14px; }}
.mii-stat .v b {{ font-size: 30px; line-height: 1; }}
.mii-stat .v span {{ font-size: 14px; color: {T["ink2"]}; }}
.mii-chip.q-btn {{ min-height: 38px; padding: 0 16px; font-size: 14px; background: rgba(255,255,255,.9) !important;
  color: {T["ink"]} !important; }}
.mii-chip.q-btn::before {{ border: 1.2px solid {T["line2"]}; }}
.mii-chip.on.q-btn {{ background: {T["ink"]} !important; color: #fff !important; }}
.mii-chip.on.q-btn::before {{ border-color: {T["ink"]}; }}
.mii-pill .q-field__control {{ border-radius: 19px !important; min-height: 38px !important; height: 38px; }}
.mii-pill .q-field__native, .mii-pill .q-field__marginal {{ min-height: 38px !important; height: 38px; }}
.mii-pill.q-select .q-field__native span {{ font-weight: 700; font-size: 14px; }}
.mii-toolbar {{ display: flex; align-items: center; gap: 10px; flex-wrap: wrap; width: 100%; }}

/* ---- tables as aligned grids (one column template for the header and every row) ---- */
.mii-table {{ width: 100%; overflow-x: auto; }}
.mii-tr {{ display: grid; grid-template-columns: var(--cols); align-items: center; column-gap: 16px;
  min-height: 62px; padding: 0 16px; border-top: 1px solid {T["line"]}; position: relative; min-width: var(--minw, 0); }}
.mii-tr.head {{ min-height: 40px; border-top: 0; font-size: 13px; font-weight: 700; color: {T["ink3"]}; }}
.mii-tr.head + .mii-tr {{ border-top: 0; }}
.mii-tr.link {{ cursor: pointer; transition: background .12s; border-radius: 0; }}
.mii-tr.link:hover {{ background: {T["canvas"]}; border-radius: 20px; border-top-color: transparent; }}
.mii-tr.link:hover + .mii-tr {{ border-top-color: transparent; }}
.mii-tr.sel {{ background: {T["pine_s"]}; border-radius: 20px; border-top-color: transparent; }}
.mii-tr.sel + .mii-tr {{ border-top-color: transparent; }}
.mii-tr.sel::before {{ content: ""; position: absolute; left: 0; top: 12px; bottom: 12px; width: 4px;
  border-radius: 2px; background: {T["pine"]}; }}
.mii-cell-strong {{ font-weight: 700; font-size: 15px; }}
.mii-pager {{ display: flex; align-items: center; justify-content: space-between; padding: 14px 16px 2px;
  border-top: 1px solid {T["line"]}; }}

/* ---- small pieces ---- */
.mii-kbd {{ display: inline-flex; align-items: center; justify-content: center; min-width: 24px; height: 24px;
  padding: 0 7px; border: 1.2px solid {T["line2"]}; border-radius: 8px; font-size: 12px; font-weight: 700;
  color: {T["ink2"]}; line-height: 1; }}
.mii-kbd.dark {{ border-color: {T["view_line"]}; color: {T["view_text"]}; }}
.mii-keys {{ display: flex; align-items: center; gap: 8px 18px; flex-wrap: wrap; font-size: 13px; color: {T["ink2"]}; }}
.mii-keys span.k {{ display: inline-flex; align-items: center; gap: 8px; }}
.mii-pillstat {{ display: inline-flex; align-items: center; height: 28px; padding: 0 12px; border-radius: 14px;
  font-size: 13px; font-weight: 700; }}
.mii-kv {{ display: grid; grid-template-columns: 140px minmax(0, 1fr); gap: 14px 16px; font-size: 14px; }}
.mii-kv dt {{ color: {T["ink2"]}; }}
.mii-kv dd {{ font-weight: 700; margin: 0; }}
.mii-dot {{ width: 10px; height: 10px; border-radius: 50%; display: inline-block; flex-shrink: 0; }}
.mii-steps {{ position: relative; }}
.mii-step {{ display: grid; grid-template-columns: 40px minmax(0, 1fr); gap: 16px; padding-bottom: 30px;
  position: relative; }}
.mii-step:not(:last-child)::after {{ content: ""; position: absolute; left: 18px; top: 40px; bottom: 0; width: 3px;
  background: {T["line"]}; }}
.mii-step.done:not(:last-child)::after {{ background: {T["pine"]}; }}
.mii-step .dot {{ width: 38px; height: 38px; border-radius: 50%; border: 2.4px solid {T["line2"]}; background: #fff;
  display: flex; align-items: center; justify-content: center; }}
.mii-step.done .dot {{ background: {T["pine"]}; border-color: {T["pine"]}; color: #fff; }}
.mii-step.now .dot {{ border-color: {T["pine"]}; background: {T["pine_s"]}; }}
.mii-step .t {{ font-size: 18px; font-weight: 700; }}
.mii-step.todo .t {{ color: {T["ink2"]}; }}
.mii-step .d {{ font-size: 14px; color: {T["ink2"]}; margin-top: 4px; }}
.mii-trail {{ display: grid; grid-template-columns: 14px 52px minmax(0, 1fr); gap: 0 10px; font-size: 14px; }}
.mii-trail .line {{ position: relative; }}
.mii-trail .line::before {{ content: ""; position: absolute; left: 4px; top: 6px; width: 10px; height: 10px;
  border-radius: 50%; background: {T["pine"]}; }}
.mii-trail .line::after {{ content: ""; position: absolute; left: 8px; top: 18px; bottom: -8px; width: 2px;
  background: {T["line2"]}; }}
.mii-trail .line.last::after {{ display: none; }}
.mii-trail > div {{ padding-bottom: 18px; }}
.mii-spin {{ width: 18px; height: 18px; border: 3px solid {T["pine"]}; border-right-color: transparent;
  border-radius: 50%; animation: miiSpin .9s linear infinite; }}
@keyframes miiSpin {{ to {{ transform: rotate(360deg); }} }}
.mii-fade {{ animation: miiFade .18s ease-out; }}
@keyframes miiFade {{ 0% {{ opacity: 0; transform: translateY(3px); }} 100% {{ opacity: 1; transform: none; }} }}

/* ---- W3 image tiles ---- */
.mii-tiles {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 16px; flex-shrink: 0; }}
@media (max-width: 640px) {{ .mii-tiles {{ grid-template-columns: minmax(0, 1fr); }} }}
.mii-tile {{ position: relative; height: clamp(200px, 17.5vw, 290px); border-radius: 20px; overflow: hidden;
  background: {T["view_bg"]}; }}
.mii-tile img {{ width: 100%; height: 100%; object-fit: contain; display: block; }}
.mii-tile .tag {{ position: absolute; left: 12px; top: 12px; background: #fff; color: {T["ink"]}; border-radius: 14px;
  padding: 4px 14px; font-size: 13px; font-weight: 700; }}
.mii-tile .ok {{ position: absolute; right: 12px; top: 12px; width: 26px; height: 26px; border-radius: 50%;
  background: {T["pine"]}; color: #fff; display: flex; align-items: center; justify-content: center; }}
.mii-tile .bad {{ background: {T["high"]}; }}
.mii-tile .meta {{ position: absolute; left: 12px; right: 12px; bottom: 12px; display: flex; gap: 8px;
  align-items: center; justify-content: space-between; }}
.mii-drop {{ border: 2px dashed {T["ink3"]}; background: {T["canvas"]}; border-radius: 20px; height: clamp(200px, 17.5vw, 290px);
  display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 6px; text-align: center;
  position: relative; transition: border-color .15s, background .15s; }}
.mii-drop:hover, .mii-drop.drag {{ border-color: {T["pine"]}; background: {T["pine_s"]}; }}
.mii-drop.off {{ border-color: {T["line2"]}; }}
.mii-drop .q-uploader {{ position: absolute; inset: 0; width: 100%; max-height: none; background: transparent;
  box-shadow: none; opacity: 0; }}
.mii-drop .q-uploader__header {{ height: 100%; }}
.mii-drop .q-uploader__header-content {{ height: 100%; }}
.mii-drop .q-uploader__header .q-btn {{ position: absolute; inset: 0; width: 100%; height: 100%; border-radius: 20px; }}
.mii-drop:focus-within {{ outline: 3px solid {T["pine"]}; outline-offset: 2px; }}

/* ---- W5 viewer ---- */
.mii-read {{ display: grid; grid-template-columns: minmax(0, 1fr) 420px; gap: 20px; width: 100%; align-items: start; }}
@media (max-width: 1279px) {{ .mii-read {{ grid-template-columns: minmax(0, 1fr); }} }}
.mii-viewer {{ padding: 20px; display: grid; grid-template-columns: 102px minmax(0, 1fr); gap: 20px;
  height: calc(100vh - 170px); min-height: 520px; }}
@media (max-width: 1279px) {{ .mii-viewer {{ height: 72vh; }} }}
.mii-thumbs {{ display: flex; flex-direction: column; gap: 14px; overflow-y: auto; }}
.mii-thumb {{ position: relative; width: 96px; height: 118px; border-radius: 14px; overflow: hidden; cursor: pointer;
  outline: 2.4px solid transparent; outline-offset: 2px; background: #0B0C0D; flex-shrink: 0; border: 0; padding: 0; }}
.mii-thumb.on {{ outline-color: {T["view_text"]}; }}
.mii-thumb img {{ width: 100%; height: 100%; object-fit: contain; }}
.mii-thumb .tag, .mii-stage .tag {{ position: absolute; background: {T["view_panel"]}; color: {T["view_text"]};
  font-size: 11.5px; font-weight: 700; border-radius: 11px; padding: 3px 10px; opacity: .92; }}
.mii-thumb .tag {{ left: 6px; bottom: 8px; }}
.mii-main {{ display: grid; grid-template-rows: minmax(0, 1fr) auto; gap: 18px; min-width: 0; min-height: 0; }}
.mii-stage {{ position: relative; background: #0B0C0D; border-radius: 20px; overflow: auto; min-height: 0; }}
.mii-stage .tag {{ left: 16px; top: 16px; font-size: 13px; padding: 6px 18px; border-radius: 15px; z-index: 2; }}
.mii-stage .frame {{ position: relative; height: 100%; margin: 0 auto; transition: width .15s, height .15s; }}
.mii-stage .frame img {{ position: absolute; inset: 0; width: 100%; height: 100%; object-fit: contain; }}
.mii-stage .heat {{ transition: opacity .12s; }}
.mii-bar {{ display: flex; align-items: center; gap: 8px 16px; flex-wrap: wrap; background: {T["view_panel"]};
  border-radius: 27px; min-height: 54px; padding: 6px 20px; color: {T["view_text"]}; font-size: 13px; }}
.mii-bar .k {{ display: inline-flex; align-items: center; gap: 8px; cursor: pointer; user-select: none;
  background: none; border: 0; color: inherit; font: inherit; padding: 4px 0; }}
.mii-bar .k:focus-visible {{ outline: 2px solid {T["view_text"]}; outline-offset: 3px; border-radius: 6px; }}
.mii-tierbox {{ border-radius: 24px; padding: 22px 24px; }}
.mii-tierbox .name {{ display: flex; align-items: center; gap: 12px; font-size: 24px; font-weight: 700; }}
.mii-tierbox .num {{ display: flex; align-items: center; gap: 16px; margin-top: 8px; }}
.mii-tierbox .num b {{ font-size: 44px; line-height: 1; }}
.mii-hidden {{ border: 1.2px dashed {T["line2"]}; background: {T["canvas"]}; border-radius: 24px; padding: 34px 20px;
  display: flex; flex-direction: column; align-items: center; gap: 8px; text-align: center; }}
.mii-share {{ display: grid; grid-template-columns: 130px minmax(0, 1fr) 40px; align-items: center; gap: 12px;
  font-size: 14px; }}

.mii-tiers.q-btn-group {{ box-shadow: none; gap: 16px; border-radius: 0; }}
.mii-tiers .q-btn {{ border-radius: 999px !important; min-height: 56px; background: #fff !important; color: {T["ink"]} !important;
  font-size: 16px; }}
.mii-tiers .q-btn::before {{ border: 1.4px solid {T["line2"]}; border-radius: 999px; }}
.mii-tiers .q-btn__content, .mii-density .q-btn__content {{ flex-wrap: nowrap; }}
.mii-tiers .q-btn .q-btn__content::before {{ content: ""; width: 16px; height: 16px; margin-right: 10px;
  background-repeat: no-repeat; background-size: contain; }}
.mii-tiers .q-btn:nth-child(1) .q-btn__content::before {{ background-image: url("data:image/svg+xml,%3Csvg%20xmlns%3D%22http%3A//www.w3.org/2000/svg%22%20viewBox%3D%220%200%2012%2012%22%20fill%3D%22%23B0412E%22%3E%3Cpath%20d%3D%22M6%201%20L11.5%2011%20L0.5%2011%20Z%22/%3E%3C/svg%3E"); }}
.mii-tiers .q-btn:nth-child(1)[aria-pressed="true"] {{ background: #F8E3DE !important; color: #B0412E !important; }}
.mii-tiers .q-btn:nth-child(1)[aria-pressed="true"]::before {{ border: 2px solid #B0412E; }}
.mii-tiers .q-btn:nth-child(2) .q-btn__content::before {{ background-image: url("data:image/svg+xml,%3Csvg%20xmlns%3D%22http%3A//www.w3.org/2000/svg%22%20viewBox%3D%220%200%2012%2012%22%20fill%3D%22%238A560C%22%3E%3Cpath%20d%3D%22M6%200.5%20L11.5%206%20L6%2011.5%20L0.5%206%20Z%22/%3E%3C/svg%3E"); }}
.mii-tiers .q-btn:nth-child(2)[aria-pressed="true"] {{ background: #F7EBD5 !important; color: #8A560C !important; }}
.mii-tiers .q-btn:nth-child(2)[aria-pressed="true"]::before {{ border: 2px solid #8A560C; }}
.mii-tiers .q-btn:nth-child(3) .q-btn__content::before {{ background-image: url("data:image/svg+xml,%3Csvg%20xmlns%3D%22http%3A//www.w3.org/2000/svg%22%20viewBox%3D%220%200%2012%2012%22%20fill%3D%22%233D6A93%22%3E%3Ccircle%20cx%3D%226%22%20cy%3D%226%22%20r%3D%225.2%22/%3E%3C/svg%3E"); }}
.mii-tiers .q-btn:nth-child(3)[aria-pressed="true"] {{ background: #E1EBF4 !important; color: #3D6A93 !important; }}
.mii-tiers .q-btn:nth-child(3)[aria-pressed="true"]::before {{ border: 2px solid #3D6A93; }}

.mii-density.q-btn-group {{ box-shadow: none; gap: 10px; border-radius: 0; }}
.mii-density .q-btn {{ border-radius: 999px !important; min-height: 46px; background: #fff !important; color: {T["ink"]} !important;
  font-weight: 400; }}
.mii-density .q-btn::before {{ border: 1.3px solid {T["line2"]}; border-radius: 999px; }}
.mii-density .q-btn[aria-pressed="true"] {{ background: {T["pine_s"]} !important; color: {T["pine_d"]} !important; font-weight: 700; }}
.mii-density .q-btn[aria-pressed="true"]::before {{ border: 2px solid {T["pine"]}; }}

/* ---- W10 report paper ---- */
.mii-desk {{ background: #EAE6E0; border-radius: 30px; padding: 26px; display: flex; justify-content: center; }}
.mii-paper {{ background: #fff; width: 100%; max-width: 560px; box-shadow: 0 8px 24px rgba(30,43,51,.12);
  padding: 34px 36px 26px; font-size: 13px; }}
.mii-paper .tierbox {{ border-radius: 14px; padding: 14px 20px; }}
.mii-paper .imgs {{ display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }}
.mii-paper .imgs > div {{ position: relative; aspect-ratio: 216 / 200; background: {T["view_bg"]}; border-radius: 14px;
  overflow: hidden; }}
.mii-paper .imgs img {{ position: absolute; inset: 0; width: 100%; height: 100%; object-fit: contain; }}
.mii-paper .q-field--outlined .q-field__control {{ border-radius: 10px; }}
.mii-switchrow {{ display: flex; align-items: center; gap: 12px; }}

@media (prefers-reduced-motion: reduce) {{ * {{ transition: none !important; animation: none !important; }} }}
"""

# NiceGUI puts Quasar's !important rules in a cascade layer, and an !important rule in a layer beats an unlayered
# one. Repeating the sheet inside the first layer ("theme") lets our !important rules win; the unlayered copy keeps
# our ordinary rules above Quasar's.
CSS = CSS + "\n@layer theme {\n" + CSS + "\n}\n"
