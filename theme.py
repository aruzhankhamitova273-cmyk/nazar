"""NAZAR — дизайн жүйесі (жоғарғы навигация, анимациялар, қараңғы hero).

Бүкіл визуал осы файлда. app.py логикасына әсер етпейді.
"""

import base64
from pathlib import Path

import streamlit as st

INK = "#0E1A2E"
INK_2 = "#3F4B5E"
MUTED = "#76808F"
PAPER = "#F3F5F9"
HAIR = "#E1E6EE"
ACCENT = "#0F3F8C"
GLOW = "#3B9BF0"

_CSS = f"""
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@500&display=swap');

:root {{
  --ink:{INK}; --ink2:{INK_2}; --muted:{MUTED}; --paper:{PAPER};
  --hair:{HAIR}; --accent:{ACCENT}; --glow:{GLOW};
  --ease: cubic-bezier(.22,.9,.3,1);
}}

/* ---------- Негіз ---------- */
html, body, .stApp {{
  font-family: 'Inter', 'Segoe UI', -apple-system, Roboto, Arial, sans-serif;
  font-variant-numeric: tabular-nums;
  -webkit-font-smoothing: antialiased;
}}
.stApp *:not([data-testid="stIconMaterial"]):not([class*="material"]) {{
  font-family: 'Inter', 'Segoe UI', -apple-system, Roboto, Arial, sans-serif;
}}
.stApp pre, .stApp pre *, .stApp code, .stApp code * {{
  font-family: 'JetBrains Mono', ui-monospace, Consolas, 'Courier New', monospace !important;
}}
/* Streamlit иконкалары (expander көрсеткісі, upload т.б.) өз шрифтін сақтайды */
[data-testid="stIconMaterial"], [class*="material-symbols"], [class*="material-icons"] {{
  font-family: 'Material Symbols Rounded', 'Material Symbols Outlined', 'Material Icons' !important;
  font-feature-settings: 'liga' !important; letter-spacing: normal !important; text-transform: none !important;
}}
.stApp {{ background: var(--paper); color: var(--ink); isolation: isolate; }}
[data-testid="stAppViewContainer"], [data-testid="stMain"] {{ background: transparent !important; position: relative; z-index: 1; }}
.stApp p, .stApp li, .stApp label {{ color: var(--ink2); line-height: 1.65; }}
h1, h2, h3, h4 {{ color: var(--ink); font-weight: 600; letter-spacing: -0.025em; }}
h2 {{ font-size: 1.6rem; }}
h3 {{ font-size: 1.1rem; margin-top: .5rem; }}
[data-testid="stCaptionContainer"], .stApp small {{ color: var(--muted); }}

/* Бүйір панельді толық жасыру: мәзір енді жоғарыда */
[data-testid="stSidebar"], [data-testid="stSidebarCollapsedControl"],
[data-testid="collapsedControl"], [data-testid="stSidebarNav"] {{ display: none !important; }}
#MainMenu, footer {{ visibility: hidden; }}
header[data-testid="stHeader"] {{ background: transparent; height: 0; }}
.block-container {{ max-width: 1180px; padding-top: 1.4rem; padding-bottom: 4rem; }}
hr {{ border: none; border-top: 1px solid var(--hair); margin: 1.8rem 0; }}

/* Жылжымалы жарық фон (aurora) */
.stApp::before {{
  content: ""; position: fixed; inset: 0 0 auto 0; height: 60vh; z-index: 0; pointer-events: none;
  background:
    radial-gradient(38% 50% at 18% 20%, rgba(59,155,240,.16), transparent 70%),
    radial-gradient(34% 46% at 82% 12%, rgba(224,178,104,.14), transparent 70%);
}}
@keyframes q-drift {{
  0%   {{ transform: translate3d(0,0,0) scale(1); }}
  100% {{ transform: translate3d(3%,6%,0) scale(1.12); }}
}}
@keyframes q-up {{
  from {{ opacity: 0; transform: translateY(16px); }}
  to   {{ opacity: 1; transform: none; }}
}}
@keyframes q-down {{
  from {{ opacity: 0; transform: translateY(-12px); }}
  to   {{ opacity: 1; transform: none; }}
}}
@keyframes q-pulse {{
  0%   {{ box-shadow: 0 0 0 0 rgba(59,155,240,.55); }}
  70%  {{ box-shadow: 0 0 0 8px rgba(59,155,240,0); }}
  100% {{ box-shadow: 0 0 0 0 rgba(59,155,240,0); }}
}}
@keyframes q-orb {{
  0%   {{ transform: translate3d(0,0,0) scale(1); }}
  100% {{ transform: translate3d(-60px,50px,0) scale(1.18); }}
}}
@keyframes q-grow {{ from {{ width: 0; }} }}

/* ---------- Жоғарғы жол: бренд + күй ---------- */
.q-top {{ display:flex; align-items:center; justify-content:space-between; padding: 6px 4px 16px;
  animation: q-down .6s var(--ease) both; }}
.q-brand {{ display:flex; align-items:center; gap:12px; }}
.q-logo {{ height: 40px; width: auto; max-width: 64px; object-fit: contain; display: block; }}
.q-logo-fallback {{ display:flex; align-items:center; justify-content:center; width:38px; height:38px; border-radius:10px;
  background: var(--ink); color:#fff; font-weight:700; }}
.q-brand-name {{ font-weight:600; font-size:.95rem; letter-spacing:.26em; color: var(--ink); line-height:1; }}
.q-brand-tag {{ font-family:'JetBrains Mono', ui-monospace, monospace; font-size:.6rem; letter-spacing:.18em;
  color: var(--muted); margin-top:5px; }}
.q-status {{ display:flex; align-items:center; gap:9px; padding: 7px 14px 7px 12px; border-radius:999px;
  background: rgba(255,255,255,.7); border:1px solid var(--hair); backdrop-filter: blur(8px);
  font-size:.78rem; font-weight:500; color: var(--ink2); }}
.q-dot {{ width:8px; height:8px; border-radius:50%; background: var(--glow); animation: q-pulse 2.2s infinite; }}

/* ---------- Навигация: жабысқақ шыны пилюль, сырғитын индикатор ---------- */
[data-testid="stElementContainer"]:has([data-testid="stRadio"]),
.element-container:has([data-testid="stRadio"]) {{
  position: sticky; top: 10px; z-index: 990; margin-bottom: .4rem;
  animation: q-down .7s .08s var(--ease) both;
}}
[data-testid="stRadio"] {{
  overflow-x: auto; overflow-y: hidden; scroll-snap-type: x proximity; -webkit-overflow-scrolling: touch;
  scrollbar-width: none; padding: 4px 4px 30px; margin-bottom: -26px;
}}
[data-testid="stRadio"]::-webkit-scrollbar {{ display: none; }}
[data-testid="stRadio"] div[role="radiogroup"] {{
  display: flex !important; flex-wrap: nowrap !important; gap: 4px !important;
  width: max-content; min-width: min(100%, 760px); margin: 0 auto; padding: 5px; border-radius: 999px;
  background: rgba(255,255,255,.74); border: 1px solid rgba(14,26,46,.08);
  backdrop-filter: blur(16px) saturate(170%); -webkit-backdrop-filter: blur(16px) saturate(170%);
  box-shadow: 0 1px 0 rgba(255,255,255,.9) inset, 0 18px 40px -18px rgba(14,26,46,.28);
}}
[data-testid="stRadio"] label:has(input[type="radio"]) {{
  position: relative; flex: 1 0 auto; display: flex !important; align-items: center; justify-content: center;
  margin: 0 !important; padding: 11px 24px; border-radius: 999px; cursor: pointer; white-space: nowrap;
  scroll-snap-align: center; transition: background .35s ease, box-shadow .35s ease, transform .25s ease;
}}
/* дөңгелек белгіні жасыру (мәтіні жоқ div / span), нағыз input көрінбейді */
[data-testid="stRadio"] label:has(input[type="radio"]) > div:not(:has(p)),
[data-testid="stRadio"] label:has(input[type="radio"]) > span:empty {{ display: none !important; }}
[data-testid="stRadio"] input[type="radio"] {{ position: absolute; opacity: 0; pointer-events: none; width: 0; height: 0; }}
[data-testid="stRadio"] label:has(input[type="radio"]):hover {{ background: rgba(15,63,140,.07); }}
[data-testid="stRadio"] label:has(input[type="radio"]) p {{
  margin: 0; white-space: nowrap; font-size: .9rem; font-weight: 500; letter-spacing: .004em; color: var(--ink2); transition: color .3s ease;
}}
[data-testid="stRadio"] label:has(input[type="radio"]):hover p {{ color: var(--ink); }}
[data-testid="stRadio"] label:has(input[type="radio"]:checked) {{
  background: linear-gradient(180deg, #173F85 0%, #0B2554 100%);
  box-shadow: 0 8px 20px -6px rgba(11,37,84,.6), 0 0 0 1px rgba(59,155,240,.22) inset;
}}
[data-testid="stRadio"] label:has(input[type="radio"]:checked) * {{ color: #FFFFFF !important; }}

/* ---------- Беттің hero тақырыбы ---------- */
.q-head {{
  position: relative; overflow: hidden; isolation: isolate; border-radius: 26px;
  padding: 46px 50px 42px; margin: 26px 0 30px; background: #071327; color: #fff;
  box-shadow: 0 40px 80px -40px rgba(7,19,39,.65), 0 0 0 1px rgba(255,255,255,.04) inset;
  animation: q-up .8s .1s var(--ease) both;
}}
.q-head::before {{
  content: ""; position: absolute; z-index: -1; width: 560px; height: 560px; right: -140px; top: -230px;
  border-radius: 50%; will-change: transform;
  background: radial-gradient(circle at 35% 35%, rgba(59,155,240,.62), rgba(59,155,240,0) 66%);
  animation: q-orb 15s ease-in-out infinite alternate;
}}
.q-head::after {{
  content: ""; position: absolute; inset: 0; z-index: -1;
  background-image: linear-gradient(rgba(255,255,255,.055) 1px, transparent 1px),
                    linear-gradient(90deg, rgba(255,255,255,.055) 1px, transparent 1px);
  background-size: 46px 46px;
  -webkit-mask-image: radial-gradient(ellipse 70% 100% at 80% 0%, #000 0%, transparent 72%);
          mask-image: radial-gradient(ellipse 70% 100% at 80% 0%, #000 0%, transparent 72%);
}}
.q-eyebrow {{ display:flex; align-items:center; gap:12px; margin-bottom: 1.3rem;
  font-family:'JetBrains Mono', ui-monospace, monospace; font-size:.72rem; letter-spacing:.2em; color:#8CC8FF; }}
.q-eyebrow b {{ font-weight:500; color:#fff; }}
.q-eyebrow i {{ font-style:normal; color:#4A5F80; }}
.q-eyebrow .q-tag {{ margin-left:auto; padding:5px 12px; border-radius:999px; border:1px solid rgba(255,255,255,.16);
  background: rgba(255,255,255,.06); color:#D5DBE2; letter-spacing:.04em; font-family:'Inter',sans-serif; font-size:.72rem; }}
.q-head h1 {{ margin:0 !important; padding:0 !important; color:#fff !important; font-weight:600;
  font-size: clamp(1.9rem, 4vw, 3rem); letter-spacing:-0.04em; line-height:1.08; max-width: 760px; }}
.q-head p {{ margin: 1rem 0 0 !important; max-width: 600px; font-size:1.02rem; line-height:1.65; color:#9AA4B0 !important; }}

/* ---------- Карталар ---------- */
[data-testid="stMetric"] {{
  background: rgba(255,255,255,.82); border: 1px solid var(--hair); border-radius: 18px; padding: 22px 24px;
  backdrop-filter: blur(6px); animation: q-up .7s var(--ease) both;
  transition: transform .35s var(--ease), box-shadow .35s var(--ease), border-color .35s ease;
}}
[data-testid="stMetric"]:hover {{ transform: translateY(-4px); border-color: rgba(15,63,140,.4);
  box-shadow: 0 24px 44px -22px rgba(14,26,46,.3); }}
[data-testid="stMetricLabel"] p {{ color: var(--muted); font-size:.7rem; font-weight:600; letter-spacing:.1em; text-transform:uppercase; }}
[data-testid="stMetricValue"] {{ color: var(--ink); font-weight:600; letter-spacing:-0.04em; }}
[data-testid="stColumn"]:nth-child(2) [data-testid="stMetric"], [data-testid="column"]:nth-child(2) [data-testid="stMetric"] {{ animation-delay:.07s; }}
[data-testid="stColumn"]:nth-child(3) [data-testid="stMetric"], [data-testid="column"]:nth-child(3) [data-testid="stMetric"] {{ animation-delay:.14s; }}
[data-testid="stColumn"]:nth-child(4) [data-testid="stMetric"], [data-testid="column"]:nth-child(4) [data-testid="stMetric"] {{ animation-delay:.21s; }}

[data-testid="stExpander"] {{
  background: rgba(255,255,255,.84); border: 1px solid var(--hair) !important; border-radius: 18px;
  overflow: hidden; animation: q-up .7s var(--ease) both; transition: border-color .3s ease, box-shadow .3s ease;
}}
[data-testid="stExpander"]:hover {{ border-color: rgba(15,63,140,.35) !important; box-shadow: 0 18px 36px -24px rgba(14,26,46,.3); }}
[data-testid="stExpander"] summary {{ font-weight:500; color: var(--ink); padding: .35rem .4rem; }}
[data-testid="stVerticalBlockBorderWrapper"] {{ border-radius: 18px; border-color: var(--hair); }}
[data-testid="stDataFrame"] {{ border: 1px solid var(--hair); border-radius: 16px; overflow: hidden; animation: q-up .7s var(--ease) both; }}
[data-testid="stAlert"] {{ border-radius: 16px; border: 1px solid var(--hair); animation: q-up .6s var(--ease) both; }}
[data-testid="stFileUploader"] section {{ background: rgba(255,255,255,.85); border: 1px dashed #BFC9DA; border-radius: 18px;
  transition: border-color .3s ease, background .3s ease; }}
[data-testid="stFileUploader"] section:hover {{ border-color: var(--accent); background:#fff; }}
[data-baseweb="input"], [data-baseweb="textarea"], [data-baseweb="select"] > div {{
  border-radius: 12px !important; background: #fff !important; border-color: var(--hair) !important;
  transition: border-color .25s ease, box-shadow .25s ease;
}}
[data-baseweb="input"]:focus-within, [data-baseweb="textarea"]:focus-within {{
  border-color: var(--accent) !important; box-shadow: 0 0 0 4px rgba(15,63,140,.12);
}}
video, [data-testid="stVideo"] {{ border-radius: 18px; }}

/* ---------- Түймелер ---------- */
.stButton > button, .stDownloadButton > button, .stFormSubmitButton > button {{
  border-radius: 12px; border: 1px solid #CCD4E2; background: #fff; color: var(--ink);
  font-weight: 500; font-size: .9rem; padding: .6rem 1.2rem;
  transition: transform .25s var(--ease), box-shadow .25s ease, border-color .25s ease, background .25s ease;
}}
.stButton > button:hover, .stDownloadButton > button:hover, .stFormSubmitButton > button:hover {{
  border-color: var(--ink); color: var(--ink); transform: translateY(-2px); box-shadow: 0 14px 26px -14px rgba(14,26,46,.4);
}}
.stButton > button:active {{ transform: translateY(0) scale(.98); }}
.stButton > button[kind="primary"], .stFormSubmitButton > button[kind="primary"], .stDownloadButton > button[kind="primary"] {{
  background: linear-gradient(180deg, #173F85, #0B2554); color:#fff; border-color:#0B2554;
}}
.stButton > button[kind="primary"]:hover {{ color:#fff; box-shadow: 0 14px 30px -10px rgba(59,155,240,.55); }}

/* ---------- Табтар ---------- */
[data-testid="stTabs"] {{ animation: q-up .7s var(--ease) both; }}
[data-baseweb="tab-list"] {{ gap: 28px; border-bottom: 1px solid var(--hair); }}
button[data-baseweb="tab"] {{ padding: 12px 0; background: transparent; color: var(--muted); font-weight:500; font-size:.93rem; transition: color .25s ease; }}
button[data-baseweb="tab"]:hover {{ color: var(--ink); }}
button[data-baseweb="tab"][aria-selected="true"] {{ color: var(--ink); }}
[data-baseweb="tab-highlight"] {{ background: linear-gradient(90deg, var(--accent), var(--glow)) !important; height: 3px; border-radius: 3px; }}
[data-baseweb="tab-border"] {{ display: none; }}

/* ---------- Аналитика: аймақ ұяшықтары ---------- */
.q-zone {{
  position: relative; overflow: hidden; background: rgba(255,255,255,.85); border: 1px solid var(--hair);
  border-radius: 18px; padding: 20px 22px 18px; margin-bottom: 16px; animation: q-up .7s var(--ease) both;
  transition: transform .35s var(--ease), box-shadow .35s var(--ease), border-color .35s ease;
}}
.q-zone:hover {{ transform: translateY(-4px); border-color: var(--zc); box-shadow: 0 24px 44px -22px rgba(14,26,46,.3); }}
.q-zone-title {{ font-family:'JetBrains Mono', ui-monospace, monospace; font-size:.68rem; letter-spacing:.16em; color: var(--muted); text-transform:uppercase; }}
.q-zone-value {{ font-size: 2.6rem; font-weight: 600; letter-spacing: -0.05em; color: var(--ink); line-height: 1.05; margin: .45rem 0 .7rem; }}
.q-zone-bar {{ height: 4px; border-radius: 4px; background: #E6EBF3; overflow: hidden; }}
.q-zone-bar span {{ display:block; height:100%; border-radius:4px; background: var(--zc); animation: q-grow 1.2s var(--ease) both; }}
.q-zone-level {{ display:block; margin-top:.7rem; font-size:.78rem; font-weight:500; color: var(--zc); }}

/* ---------- Футер ---------- */
.q-footer {{ margin-top: 3.5rem; padding-top: 1.3rem; border-top: 1px solid var(--hair); display:flex;
  justify-content:space-between; gap:1rem; flex-wrap:wrap; font-size:.76rem; color: var(--muted); }}

/* ---------- Телефон ---------- */
@media (max-width: 700px) {{
  .block-container {{ padding-left: 1rem; padding-right: 1rem; }}
  .q-head {{ padding: 30px 24px 28px; border-radius: 22px; }}
  .q-eyebrow .q-tag {{ display: none; }}
  .q-status span.q-st-text {{ display: none; }}
  .q-status {{ padding: 9px; }}
}}
/* Бетте видео (LIVE камера, демо-видео) ойнап тұрғанда ауыр эффектілерді толық өшіреміз */
.stApp:has(video) *, .stApp:has(video) *::before, .stApp:has(video) *::after {{
  animation: none !important;
  backdrop-filter: none !important; -webkit-backdrop-filter: none !important;
  transition: none !important;
}}
.stApp:has(video) [data-testid="stRadio"] div[role="radiogroup"] {{ background: #FFFFFF; }}
@media (prefers-reduced-motion: reduce) {{
  *, *::before, *::after {{ animation: none !important; transition: none !important; }}
}}
</style>
"""

def _logo_html() -> str:
    """assets/logo.png -> base64 <img>. Файл жоқ болса, қарапайым белгі."""
    path = Path(__file__).resolve().parent / "assets" / "logo.png"
    try:
        data = base64.b64encode(path.read_bytes()).decode("ascii")
        return f'<img class="q-logo" alt="NAZAR" src="data:image/png;base64,{data}">'
    except OSError:
        return '<span class="q-logo-fallback">N</span>'


def apply_theme():
    """Жалпы CSS-ті бір рет қосады."""
    st.markdown(_CSS, unsafe_allow_html=True)


def top_nav(options, status: str = "Жүйе дайын"):
    """Жоғарғы бренд жолы + сырғитын навигация. Таңдалған бет атауын қайтарады."""
    st.markdown(
        f'<div class="q-top"><div class="q-brand">{_logo_html()}<div>'
        '<div class="q-brand-name">NAZAR</div>'
        '<div class="q-brand-tag">AI FOR SAFE SCHOOL</div></div></div>'
        f'<div class="q-status"><span class="q-dot"></span><span class="q-st-text">{status}</span></div></div>',
        unsafe_allow_html=True,
    )
    keys = list(options)
    return st.radio(
        "Басқару мәзірі",
        keys,
        horizontal=True,
        label_visibility="collapsed",
        key="qorgau_top_nav",
    )


def page_header(index: str, title: str, subtitle: str = "", badge: str = ""):
    """Қараңғы, анимациялы hero-тақырып."""
    tag = f'<span class="q-tag">{badge}</span>' if badge else ""
    sub = f"<p>{subtitle}</p>" if subtitle else ""
    st.markdown(
        f'<div class="q-head"><div class="q-eyebrow">NAZAR{tag}</div>'
        f"<h1>{title}</h1>{sub}</div>",
        unsafe_allow_html=True,
    )


def footer(text: str):
    st.markdown(
        f'<div class="q-footer"><span>{text}</span><span>Prototype</span></div>',
        unsafe_allow_html=True,
    )
