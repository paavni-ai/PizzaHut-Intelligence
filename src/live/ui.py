"""Pizza Hut UAE market intelligence — Streamlit pages over automatically collected data."""
from __future__ import annotations

import html
import io
import re
from datetime import datetime, timezone
from typing import Any, Optional

import altair as alt
import pandas as pd
import streamlit as st

from src.live import store
from src.live.analysis import (ALL_BRANDS, CHANNEL_ORDER, COMPETITORS, OTHER_CHAINS, PH, PLATFORM_LABELS, SIZE_ORDER,
                               channel_name, comparison, label as _label, price_index_history, promotion_status, summarize_moves, is_minor_offer)
from src.live.matching import describe_key

# Validated categorical palette (CVD-safe across all pairs); Pizza Hut red anchors the set.
# Other chains share one neutral so the palette never exceeds what readers can separate.
BRAND_COLORS = {PH: "#C8102E", "Domino's": "#2a78d6", "Papa John's": "#1baf7a", "Freedom Pizza": "#eda100",
                "Other chains": "#A8A29E"}
FRESH_HOURS = 30
MONEY = "AED %.2f"
FONT = "Inter, -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif"
INK, MUTED, LINE = "#1C1917", "#78716C", "#ECE5DB"


# ---------------------------------------------------------------------------
# Design system
# ---------------------------------------------------------------------------
def apply_styles() -> None:
    st.markdown(
        """
        <style>
        @import url('https://fonts.googleapis.com/css2?family=Fraunces:opsz,wght@9..144,500;9..144,600;9..144,700&family=Inter:wght@400;500;600;700&display=swap');
        :root {
          --cream:#FBF7F1; --card:#FFFFFF; --ink:#1C1917; --muted:#78716C; --line:#ECE5DB;
          --red:#C8102E; --red-deep:#8F0B20; --shadow:0 1px 2px rgba(28,25,23,.04), 0 10px 30px rgba(28,25,23,.07);
        }
        html, body, [class*="css"], .stMarkdown, .stText, input, textarea, button, select {
          font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
        }
        .stApp {background: var(--cream);}
        #MainMenu, footer, [data-testid="stDecoration"], [data-testid="stToolbar"] {visibility:hidden; height:0;}
        header[data-testid="stHeader"] {background: transparent;}
        .block-container {padding-top: 1.6rem; padding-bottom: 4rem; max-width: 1320px;}

        /* Sidebar */
        [data-testid="stSidebar"] {background: #1C1917; border-right: none;}
        [data-testid="stSidebar"] * {color: #F5EFE6;}
        [data-testid="stSidebar"] .brand {font-family:'Fraunces', Georgia, serif; font-size:1.45rem; font-weight:700; line-height:1.1;}
        [data-testid="stSidebar"] .brand span {color:#FF4D5E;}
        [data-testid="stSidebar"] .brand-sub {font-size:.74rem; letter-spacing:.14em; text-transform:uppercase; color:#A8A29E !important; margin-top:6px;}
        [data-testid="stSidebar"] [role="radiogroup"] {gap: 2px;}
        [data-testid="stSidebar"] [role="radiogroup"] label {padding: 9px 14px; border-radius: 10px; width: 100%; transition: background .15s;}
        [data-testid="stSidebar"] [role="radiogroup"] label:hover {background: rgba(255,255,255,.06);}
        [data-testid="stSidebar"] [data-testid="stRadioOption"] > div > div:first-child:not([data-testid]) {display:none !important;}
        [data-testid="stSidebar"] [role="radiogroup"], [data-testid="stSidebar"] [role="radiogroup"] > label,
        [data-testid="stSidebar"] [data-baseweb="radio"] {width:100%;}
        [data-testid="stSidebar"] [data-testid="stRadioOption"][data-selected="true"] {background: var(--red) !important;}
        [data-testid="stSidebar"] [role="radiogroup"] label p {font-size: .95rem; font-weight: 500;}
        [data-testid="stSidebar"] .foot {font-size:.78rem; color:#A8A29E !important; line-height:1.5;}

        /* Typography */
        .eyebrow {font-size:.74rem; letter-spacing:.16em; text-transform:uppercase; font-weight:600;}
        .page-title {font-family:'Fraunces', Georgia, serif; font-size:2.3rem; font-weight:650; color:var(--ink); margin:.2rem 0 .3rem 0; letter-spacing:-.01em;}
        .page-sub {color:var(--muted); font-size:.95rem; margin:0 0 1.6rem 0;}
        .sec-title {font-family:'Fraunces', Georgia, serif; font-size:1.45rem; font-weight:600; color:var(--ink); margin:2.2rem 0 .15rem 0;}
        .sec-sub {color:var(--muted); font-size:.88rem; margin:0 0 .9rem 0;}

        /* Hero */
        .hero {position:relative; overflow:hidden; border-radius:24px; padding:38px 40px 56px 40px; color:#FFF8F0;
               display:grid; grid-template-columns:minmax(0,1.35fr) minmax(0,1fr); align-items:center; gap:24px;
               background: radial-gradient(120% 140% at 100% 0%, #E2233F 0%, #C8102E 40%, #8F0B20 100%); box-shadow: var(--shadow);}
        .hero .eyebrow {color:#FFD7DC;}
        .hero h1 {font-family:'Fraunces', Georgia, serif; font-weight:650; font-size:2.6rem; line-height:1.08; margin:.5rem 0 .6rem 0; max-width: 640px; color:#FFF8F0;}
        .hero p {color:#FFE4E6; font-size:.95rem; margin:0;}
        .hero .plates {display:flex; justify-content:flex-end; align-items:center; padding-right:6px;}
        .hero .plates img {width:138px; height:138px; object-fit:cover; border-radius:50%; border:5px solid rgba(255,255,255,.92);
               box-shadow:0 14px 30px rgba(0,0,0,.25); margin-left:-30px; background:#fff;}
        .hero .plates img:nth-child(2) {width:168px; height:168px; z-index:2;}
        @media (max-width: 1100px) {.hero {grid-template-columns:1fr;} .hero .plates {display:none;}}

        /* KPI row */
        .kpis {display:grid; grid-template-columns:repeat(4, minmax(0,1fr)); gap:16px; margin-top:-26px; padding:0 22px; position:relative; z-index:3;}
        .kpi {background:var(--card); border-radius:18px; padding:18px 20px; box-shadow:var(--shadow); border:1px solid rgba(236,229,219,.7);}
        .kpi .label {font-size:.72rem; letter-spacing:.12em; text-transform:uppercase; color:var(--muted); font-weight:600;}
        .kpi .value {font-family:'Fraunces', Georgia, serif; font-size:2.05rem; font-weight:650; color:var(--ink); margin-top:6px; line-height:1.1;}
        .kpi .value.bad {color:var(--red);} .kpi .value.good {color:#15803D;}
        .kpi .note {font-size:.82rem; color:var(--muted); margin-top:4px;}
        @media (max-width: 900px) {.kpis {grid-template-columns:repeat(2, minmax(0,1fr)); margin-top:16px; padding:0;}}

        /* Cards */
        [data-testid="stVerticalBlockBorderWrapper"]:has(> div > [data-testid="stVerticalBlock"]) {border-radius:20px;}
        div[data-testid="stVerticalBlockBorderWrapper"] {background:var(--card); border:1px solid var(--line) !important; border-radius:20px !important; box-shadow:var(--shadow);}
        .grid {display:grid; grid-template-columns:repeat(auto-fill, minmax(230px, 1fr)); gap:18px;}
        .food {background:var(--card); border-radius:18px; overflow:hidden; box-shadow:var(--shadow); border:1px solid rgba(236,229,219,.7); display:flex; flex-direction:column;}
        .food img.ph {width:100%; aspect-ratio:4/3; object-fit:cover; display:block; background:#F3ECE2;}
        .food .noimg {width:100%; aspect-ratio:4/3; background:linear-gradient(135deg,#F5EFE6,#EADFCF);}
        .food .body {padding:14px 16px 16px 16px; display:flex; flex-direction:column; gap:6px; flex:1;}
        .food .name {font-weight:600; color:var(--ink); font-size:.98rem; line-height:1.3;}
        .food .desc {color:var(--muted); font-size:.82rem; line-height:1.4; flex:1;}
        .food .row {display:flex; align-items:baseline; gap:8px; margin-top:4px; flex-wrap:wrap;}
        .price {background:var(--red); color:#fff; font-weight:700; border-radius:999px; padding:4px 12px; font-size:.9rem;}
        .was {color:var(--muted); text-decoration:line-through; font-size:.85rem;}
        .tag {font-size:.72rem; font-weight:600; color:var(--muted); background:#F5EFE6; border-radius:999px; padding:3px 9px;}
        .save {font-size:.72rem; font-weight:700; color:#15803D; background:#DCFCE7; border-radius:999px; padding:3px 9px;}

        /* Brand cards */
        .brands {display:grid; grid-template-columns:repeat(3, minmax(0,1fr)); gap:18px;}
        .brand-card {background:var(--card); border-radius:20px; box-shadow:var(--shadow); border:1px solid rgba(236,229,219,.7); overflow:hidden;}
        .brand-card .top {height:6px;}
        .brand-card .inner {padding:18px 20px 20px 20px;}
        .brand-card .bname {font-family:'Fraunces', Georgia, serif; font-size:1.3rem; font-weight:650; color:var(--ink);}
        .brand-card .stat {display:flex; justify-content:space-between; padding:9px 0; border-bottom:1px solid #F3ECE2; font-size:.9rem;}
        .brand-card .stat:last-child {border-bottom:none;}
        .brand-card .stat span:first-child {color:var(--muted);}
        .brand-card .stat span:last-child {font-weight:600; color:var(--ink); text-align:right;}
        @media (max-width: 900px) {.brands {grid-template-columns:1fr;}}

        /* Lists */
        .rank {display:flex; justify-content:space-between; align-items:center; padding:10px 0; border-bottom:1px solid #F3ECE2; font-size:.92rem;}
        .rank:last-child {border-bottom:none;}
        .rank .item {color:var(--ink); font-weight:500;}
        .rank .meta {color:var(--muted); font-size:.8rem;}
        .chip-up {background:#FDE8EB; color:#B00D29; font-weight:700; border-radius:999px; padding:3px 10px; font-size:.82rem; white-space:nowrap;}
        .chip-down {background:#DCFCE7; color:#15803D; font-weight:700; border-radius:999px; padding:3px 10px; font-size:.82rem; white-space:nowrap;}

        /* Widgets */
        .stTabs [data-baseweb="tab-list"] {gap: 8px; border-bottom:none;}
        .stTabs button[role="tab"] {background:#F1E9DD; border-radius:999px; padding:8px 20px !important; height:auto; border:none;}
        .stTabs button[role="tab"] p {font-weight:600; font-size:.92rem;}
        .stTabs button[role="tab"][aria-selected="true"] {background:var(--ink) !important;}
        .stTabs button[role="tab"][aria-selected="true"] p {color:#fff !important;}
        .stTabs [data-baseweb="tab-highlight"], .stTabs [data-baseweb="tab-border"] {display:none;}
        [data-testid="stDataFrame"] {border-radius:14px; overflow:hidden;}
        .stDownloadButton button {border-radius:999px; border:1px solid var(--ink); background:transparent; font-weight:600;}
        .stDownloadButton button:hover {background:var(--ink); color:#fff;}

        /* Grouped navigation (st.page_link) */
        [data-testid="stSidebar"] .nav-label {font-size:.68rem; letter-spacing:.16em; text-transform:uppercase; color:#8A817A !important;
               font-weight:600; margin:22px 0 16px 14px; display:block;}
        [data-testid="stSidebar"] [data-testid="stPageLink"] a {padding:8px 14px; border-radius:10px; gap:0; transition:background .15s;}
        [data-testid="stSidebar"] [data-testid="stPageLink"] a:hover {background:rgba(255,255,255,.07);}
        [data-testid="stSidebar"] [data-testid="stElementContainer"]:has(.nav-active) + [data-testid="stElementContainer"] a {background:var(--red) !important;}
        [data-testid="stSidebar"] .nav-active {display:none;}
        [data-testid="stSidebar"] [data-testid="stPageLink"] p {font-size:.93rem; font-weight:500;}
        [data-testid="stSidebar"] [data-testid="stVerticalBlock"] {gap:2px;}

        /* Decision KPI strip: equal-height cards sized to their count */
        .kpis.flat {margin-top:4px; padding:0; grid-template-columns:repeat(var(--n,4), minmax(0,1fr)); margin-bottom:6px;}
        .kpis.flat .kpi {display:flex; flex-direction:column; min-height:112px; padding:16px 18px;}
        .kpis.flat .kpi .value {font-size:1.7rem;}
        .kpis.flat .kpi .note {margin-top:auto; padding-top:6px;}
        .kpis.flat .kpi .label {min-height:2.4em;} .kpis.flat .kpi .value.bad {color:var(--red);} .kpis.flat .kpi .value.good {color:#15803D;}
        @media (max-width: 900px) {.kpis.flat {grid-template-columns:repeat(2, minmax(0,1fr));}}

        /* Question rows on the Decision desk */
        .stButton button[kind="tertiary"] {justify-content:flex-start; text-align:left; padding:9px 12px; border-radius:10px; width:100%;
               color:var(--ink); font-weight:500; background:transparent; border:none;}
        .stButton button[kind="tertiary"]:hover {background:#F6EFE4; color:var(--red);}
        .stButton button[kind="tertiary"] p {font-size:.92rem; text-align:left;}
        [data-testid="stBaseButton-tertiary"] {justify-content:flex-start !important;}
        [data-testid="stBaseButton-tertiary"] > div {width:100%; justify-content:flex-start !important;}
        [data-testid="stBaseButton-tertiary"] span[data-has-shortcut] {width:100%; justify-content:flex-start !important; gap:10px; text-align:left;}
        .ws-head {display:flex; align-items:baseline; justify-content:space-between; gap:12px; margin-bottom:2px;}
        .ws-head .t {font-family:'Fraunces', Georgia, serif; font-size:1.25rem; font-weight:600; color:var(--ink);}
        .ws-head .k {font-size:.68rem; letter-spacing:.14em; text-transform:uppercase; color:var(--red); font-weight:700;}
        .chip-mid {background:#FEF3C7; color:#92400E; font-weight:700; border-radius:999px; padding:3px 10px; font-size:.78rem; white-space:nowrap;}
        .f-head {display:flex; align-items:center; gap:10px; margin-bottom:6px;}
        .f-owner {font-size:.74rem; letter-spacing:.1em; text-transform:uppercase; color:var(--muted); font-weight:600;}
        .f-title {font-family:'Fraunces', Georgia, serif; font-size:1.3rem; font-weight:600; color:var(--ink); line-height:1.25;}
        .f-sum {color:#3F3A36; font-size:.95rem; margin:6px 0 10px 0; line-height:1.5;}
        .f-next {background:#FBF3E6; border-radius:12px; padding:10px 14px; font-size:.9rem; color:#3F3A36; margin-bottom:8px;}
        .f-next b {color:var(--red); margin-right:6px; text-transform:uppercase; font-size:.72rem; letter-spacing:.1em;}
        .ws-sub {color:var(--muted); font-size:.84rem; margin:0 0 6px 0;}
        .legend-note {font-size:.8rem; color:var(--muted);}
        </style>
        """,
        unsafe_allow_html=True,
    )
    alt.themes.register("ph", _altair_theme)
    alt.themes.enable("ph")


def _altair_theme() -> dict:
    return {"config": {
        "background": "transparent",
        "font": FONT,
        "view": {"stroke": None},
        "axis": {"labelColor": MUTED, "titleColor": MUTED, "labelFontSize": 12, "titleFontSize": 12,
                 "titleFontWeight": 500, "gridColor": "#F1EBE2", "domain": False, "tickColor": LINE},
        "legend": {"labelColor": INK, "labelFontSize": 12, "symbolSize": 120},
    }}


def esc(value: Any) -> str:
    return html.escape("" if value is None or (isinstance(value, float) and pd.isna(value)) else str(value))


def page_header(eyebrow: str, title: str, subtitle: str) -> None:
    st.markdown(f'<div class="eyebrow" style="color:var(--red)">{esc(eyebrow)}</div>'
                f'<div class="page-title">{esc(title)}</div><p class="page-sub">{esc(subtitle)}</p>',
                unsafe_allow_html=True)


def section(title: str, subtitle: Optional[str] = None) -> None:
    st.markdown(f'<div class="sec-title">{esc(title)}</div>'
                + (f'<p class="sec-sub">{esc(subtitle)}</p>' if subtitle else ""), unsafe_allow_html=True)


def aed(value: Any) -> str:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return "—"
    if pd.isna(v):
        return "—"
    return f"AED {v:,.2f}".replace(".00", "")


def min_text(value: Any) -> str:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return "Not shown"
    return "Not shown" if pd.isna(v) else ("No minimum" if v == 0 else aed(v))


def fee_text(value: Any) -> str:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return "Not shown"
    if pd.isna(v):
        return "Not shown"
    return "Free" if v == 0 else aed(v)


# ---------------------------------------------------------------------------
# Data access
# ---------------------------------------------------------------------------
@st.cache_data(ttl=1800, show_spinner=False)
def _menu() -> pd.DataFrame:
    return _label(pd.DataFrame(store.get_latest_menu()))


@st.cache_data(ttl=1800, show_spinner=False)
def _fees() -> pd.DataFrame:
    return _label(pd.DataFrame(store.get_latest_fees()))


@st.cache_data(ttl=1800, show_spinner=False)
def _promos() -> pd.DataFrame:
    return _label(pd.DataFrame(store.get_latest_promotions()))


@st.cache_data(ttl=1800, show_spinner=False)
def _sources() -> pd.DataFrame:
    return _label(pd.DataFrame(store.get_sources_status()))


def _age_hours(ts: Any) -> Optional[float]:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(str(ts))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - dt).total_seconds() / 3600


def _fmt_age(ts: Any) -> str:
    h = _age_hours(ts)
    if h is None:
        return "never"
    if h < 1:
        return f"{max(int(h * 60), 1)} min ago"
    if h < 48:
        return f"{h:.0f} h ago"
    return f"{h / 24:.0f} days ago"


def _updated_line() -> str:
    src = _sources()
    if src.empty or not src["last_success_at"].notna().any():
        return "Awaiting first collection"
    menu = _menu()
    areas = " & ".join(sorted(menu["area_name"].unique())) if not menu.empty else ""
    platforms = " & ".join(sorted(menu["Platform"].unique())) if not menu.empty else ""
    return f"Updated {_fmt_age(src['last_success_at'].dropna().max())} · {areas} · {platforms}"


@st.cache_data(ttl=1800, show_spinner=False)
def _moves(days: float) -> pd.DataFrame:
    return _label(pd.DataFrame(store.get_price_changes(days=days)))


@st.cache_data(ttl=1800, show_spinner=False)
def _menu_changes(days: float) -> pd.DataFrame:
    return _label(pd.DataFrame(store.get_menu_changes(days=days)))


@st.cache_data(ttl=1800, show_spinner=False)
def _promo_life() -> pd.DataFrame:
    return promotion_status()


def _empty_state() -> None:
    st.info("No collected data is available yet for this view. Collection runs automatically every 6 hours; "
            "see Data status for the latest run.")


def _stale_notice() -> None:
    src = _sources()
    if src.empty:
        return
    worked = src[src["last_success_at"].notna()]
    stale = worked[worked["last_success_at"].map(lambda t: (_age_hours(t) or 1e9) > FRESH_HOURS)]
    if not stale.empty:
        names = ", ".join(sorted({f"{r.Brand} ({r.Platform})" for r in stale.itertuples()}))
        st.warning(f"Some figures are older than {FRESH_HOURS} hours: {names}. See Data status.")


def _excel(frames: dict[str, pd.DataFrame], filename: str) -> None:
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        for sheet, frame in frames.items():
            frame.to_excel(writer, sheet_name=sheet[:31], index=False)
    st.download_button("Download Excel", buffer.getvalue(), file_name=filename,
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


# ---------------------------------------------------------------------------
# Comparison model
# ---------------------------------------------------------------------------
def _channels(df: pd.DataFrame) -> list[str]:
    return [c for c in CHANNEL_ORDER if c in df.columns]


def _table_cols(df: pd.DataFrame) -> list[str]:
    return ["Item", *_channels(df)] + [c for c in ("Cheapest rival", "Gap (AED)", "Gap (%)") if c in df.columns]


def _money_cols(df: pd.DataFrame) -> dict:
    cfg = {c: st.column_config.NumberColumn(c, format=MONEY) for c in _channels(df)}
    if "Gap (AED)" in df.columns:
        cfg["Gap (AED)"] = st.column_config.NumberColumn("Pizza Hut vs cheapest (AED)", format="%+.2f")
        cfg["Gap (%)"] = st.column_config.NumberColumn("Gap %", format="%+.1f%%")
    return cfg


def color_group(brand: str) -> str:
    return brand if brand in BRAND_COLORS else "Other chains"


def brand_color(field: str, groups: list[str], legend: bool = True) -> alt.Color:
    domain = [g for g in BRAND_COLORS if g in groups]
    return alt.Color(f"{field}:N", scale=alt.Scale(domain=domain, range=[BRAND_COLORS[g] for g in domain]),
                     legend=alt.Legend(orient="top", title=None, direction="horizontal") if legend else None)


def dot_plot(table: pd.DataFrame, height_per_row: int = 30) -> alt.LayerChart:
    """One row per item, one mark per brand x platform. Colour = brand, shape = platform;
    Pizza Hut marks are larger. Grey rule spans the market's price range for the item."""
    channels = _channels(table)
    long = table.melt(id_vars=["Item"], value_vars=channels, var_name="Channel", value_name="AED").dropna()
    long["Brand"] = long["Channel"].str.split(" · ").str[0]
    long["Platform"] = long["Channel"].str.split(" · ").str[1]
    long["Group"] = long["Brand"].map(color_group)
    order = list(table["Item"])
    y = alt.Y("Item:N", sort=order, title=None, axis=alt.Axis(labelLimit=260, ticks=False, grid=False,
                                                               labelColor=INK, labelFontSize=12.5))
    rule = alt.Chart(long).mark_rule(color="#E7DFD3", strokeWidth=3, strokeCap="round").encode(
        y=y, x=alt.X("min(AED):Q"), x2="max(AED):Q")
    marks = alt.Chart(long).mark_point(filled=True, opacity=1, stroke="#FFFFFF", strokeWidth=1.5).encode(
        y=y,
        x=alt.X("AED:Q", title="Price (AED)", scale=alt.Scale(zero=False, nice=True),
                axis=alt.Axis(grid=True, tickCount=8)),
        color=brand_color("Group", list(set(long["Group"]))),
        shape=alt.Shape("Platform:N", scale=alt.Scale(domain=["Brand website", "Talabat"],
                                                      range=["circle", "square"]), legend=None),
        size=alt.condition(alt.datum.Brand == PH, alt.value(260), alt.value(120)),
        tooltip=["Item", "Brand", "Platform", alt.Tooltip("AED:Q", format=".2f", title="Price (AED)")])
    return (rule + marks).properties(height=max(240, height_per_row * len(order)), padding={"left": 12, "right": 8})


# ---------------------------------------------------------------------------
# Visual blocks
# ---------------------------------------------------------------------------
def _offer_title(title: str) -> str:
    return re.sub(r":\s*AED.*$", "", title or "").strip()


def food_cards(rows: list[dict], limit: int = 8) -> None:
    cards = []
    for r in rows[:limit]:
        img = r.get("image_url")
        media = f'<img class="ph" loading="lazy" src="{esc(img)}" alt="">' if img else '<div class="noimg"></div>'

        price = r.get("price")
        was = r.get("was")
        badges = []
        if was and price and was > price:
            badges.append(f'<span class="save">Save {round((1 - price / was) * 100)}%</span>')
        if r.get("tag"):
            badges.append(f'<span class="tag">{esc(r["tag"])}</span>')
        cards.append(
            f'<div class="food">{media}<div class="body">'
            f'<div class="name">{esc(r.get("name"))}</div>'
            f'<div class="desc">{esc((r.get("desc") or "")[:110])}</div>'
            f'<div class="row">{f"<span class=price>{aed(price)}</span>" if price else ""}'
            f'{f"<span class=was>{aed(was)}</span>" if was and price and was > price else ""}{"".join(badges)}</div>'
            f'</div></div>')
    st.markdown(f'<div class="grid">{"".join(cards)}</div>', unsafe_allow_html=True)


def _promo_rows(promos: pd.DataFrame) -> list[dict]:
    rows, seen = [], set()
    for p in promos.itertuples():
        name = _offer_title(p.title)
        if name in seen:
            continue
        seen.add(name)
        price = p.price if pd.notna(p.price) else None
        was = price + p.discount_amount if price is not None and pd.notna(p.discount_amount) else None
        desc = p.description if isinstance(p.description, str) else ""
        if desc.startswith("Shown on the Talabat"):
            desc = ""
        rows.append({"name": name, "desc": desc, "price": price, "was": was,
                     "image_url": getattr(p, "image_url", None) if isinstance(getattr(p, "image_url", None), str) else None,
                     "tag": p.Platform})
    # Offers with photos first; those read best as cards.
    return sorted(rows, key=lambda r: (r["image_url"] is None, -(r["was"] or 0) + (r["price"] or 0)))



# ---------------------------------------------------------------------------
# Morning briefing sign-up and "what changed"
# ---------------------------------------------------------------------------
def _briefing_active() -> bool:
    try:
        return str(st.secrets.get("BRIEFING_ACTIVE", "")).lower() in ("1", "true", "yes")
    except Exception:
        return False


@st.dialog("Get the morning briefing")
def _signup_dialog() -> None:
    st.markdown("A short email every morning: competitor price moves, new and ended offers, menu launches, "
                "and how Pizza Hut is showing on Talabat across the UAE.")
    with st.form("signup", border=False):
        email = st.text_input("Work email", placeholder="name@company.com")
        if st.form_submit_button("Subscribe", type="primary", width="stretch"):
            try:
                outcome = store.add_subscriber(email)
            except ValueError as exc:
                st.error(str(exc))
                return
            msg = {"added": "You're subscribed.", "reactivated": "Welcome back — you're subscribed again.",
                   "exists": "You're already subscribed."}[outcome]
            if not _briefing_active():
                msg += " Email delivery for this prototype starts once it is switched on; today's briefing is on the Briefing page."
            st.success(msg)


def briefing_signup() -> None:
    left, right = st.columns([5, 1.4], vertical_alignment="center")
    left.markdown('<span class="eyebrow" style="color:var(--muted)">Morning briefing</span> '
                  '<span style="color:var(--muted);font-size:.9rem">— the day\'s market changes in your inbox.</span>',
                  unsafe_allow_html=True)
    if right.button("Get the briefing", type="primary", width="stretch"):
        _signup_dialog()


def _change_card(title: str, rows: list[str], empty: str) -> str:
    body = "".join(rows) if rows else f'<div class="meta" style="padding:10px 0">{esc(empty)}</div>'
    return (f'<div class="kpi" style="height:100%"><div class="label">{esc(title)}</div>'
            f'<div style="margin-top:6px">{body}</div></div>')


def what_changed(hours: float = 26, rivals_only: bool = False) -> None:
    days = hours / 24
    moves = _moves(days)
    menu_changes = _menu_changes(days)
    promos = _promo_life()
    cutoff = pd.Timestamp.now(tz="UTC") - pd.Timedelta(hours=hours)
    new = promos[promos["status"] == "New"] if not promos.empty else promos
    ended = promos[(promos["status"] == "Ended") & (pd.to_datetime(promos["ended_at"], utc=True) > cutoff)] \
        if not promos.empty else promos
    if rivals_only:  # the Pizza Hut team already knows its own changes
        moves = moves[moves["Brand"] != PH] if not moves.empty else moves
        menu_changes = menu_changes[menu_changes["Brand"] != PH] if not menu_changes.empty else menu_changes
        new = new[(new["Brand"] != PH) & ~new["title"].map(is_minor_offer)] if not new.empty else new
        ended = ended[(ended["Brand"] != PH) & ~ended["title"].map(is_minor_offer)] if not ended.empty else ended

    def li(main: str, right: str, meta: str) -> str:
        return (f'<div class="rank"><div><div class="item">{esc(main)}</div><div class="meta">{esc(meta)}</div></div>'
                f'<span style="font-weight:600;white-space:nowrap">{esc(right)}</span></div>')

    if rivals_only:
        summ = summarize_moves(moves)
        move_card = _change_card(f"Price moves · {int(summ['items'].sum()) if not summ.empty else 0} items", [
            li(f"{r.Brand} · {r.Platform}", f"{r.median_pct:+.0f}%", r.headline) for r in summ.head(6).itertuples()],
            "No price changes.")
    else:
        move_card = _change_card(f"Price moves · {len(moves)}", [
            li(f"{m.Brand} · {m.item_name}", f"{aed(m.previous_price)} → {aed(m.current_price)}",
               f"{m.Platform} · {m.area_name} {m.size_label or ''}") for m in moves.head(6).itertuples()],
            "No price changes.")
    cards = [
        move_card,
        _change_card(f"New offers · {len(new)}", [
            li(f"{o.Brand}", aed(o.price) if pd.notna(o.price) else "", f"{o.title} · {o.Platform}")
            for o in new.head(6).itertuples()], "No new offers."),
        _change_card(f"Ended offers · {len(ended)}", [
            li(f"{o.Brand}", f"ran {o.running_days} d", f"{o.title} · {o.Platform}") for o in ended.head(6).itertuples()],
            "No offers ended."),
        _change_card(f"Menu launches · {int((menu_changes['change'] == 'added').sum()) if not menu_changes.empty else 0}", [
            li(f"{m.Brand} · {m.item_name}", "New" if m.change == "added" else "Removed", f"{m.Platform} · {m.area_name}")
            for m in menu_changes.head(6).itertuples()] if not menu_changes.empty else [],
            "No items added or removed."),
    ]
    st.markdown(f'<div class="kpis" style="margin-top:0;padding:0">{"".join(cards)}</div>', unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------
def _offer_tag(status: dict, brand: str, platform: str, name: str) -> str:
    st_, days_ = status.get((brand, platform, name), (None, None))
    return "New today" if st_ == "New" else (f"Running {days_} days" if days_ else platform)


def page_watch() -> None:
    """Home page: what the competition is doing. Pizza Hut's own offers live on their own page."""
    menu, fees, promos = _menu(), _fees(), _promos()
    if menu.empty or PH not in set(menu["Brand"]):
        page_header("Competitor watch", "What the competition is doing", _updated_line())
        _empty_state()
        return
    briefing_signup()
    rivals = [b for b in ALL_BRANDS if b != PH and b in set(menu["Brand"])]
    rival_promos = promos[promos["Brand"] != PH] if not promos.empty else promos
    rp = menu[(menu["Brand"] != PH) & (menu["kind"] == "pizza") & menu["image_url"].notna()] if "image_url" in menu else menu.iloc[0:0]
    photos = rp.drop_duplicates("Brand")["image_url"].head(3).tolist()
    plates = "".join(f'<img loading="lazy" src="{esc(u)}" alt="">' for u in photos)
    st.markdown(
        f'<div class="hero"><div><div class="eyebrow">Competitor watch · UAE</div>'
        f'<h1>What Pizza Hut\'s rivals are doing right now</h1>'
        f'<p>{esc(_updated_line())}</p></div><div class="plates">{plates}</div></div>', unsafe_allow_html=True)

    moves = _moves(26 / 24)
    moves = moves[moves["Brand"] != PH] if not moves.empty else moves
    summ = summarize_moves(moves)
    cuts = int(summ.loc[summ["direction"] == "cut", "items"].sum()) if not summ.empty else 0
    rises = int(summ.loc[summ["direction"] == "rise", "items"].sum()) if not summ.empty else 0
    status = _promo_life()
    new = status[(status["status"] == "New") & (status["Brand"] != PH) & ~status["title"].map(is_minor_offer)] \
        if not status.empty else status
    pct = rival_promos[rival_promos["discount_pct"].notna()] if not rival_promos.empty else rival_promos
    deepest = pct.sort_values("discount_pct", ascending=False).iloc[0] if not pct.empty else None
    table = comparison(menu, brands=[PH, *COMPETITORS])
    gap = table.dropna(subset=["Gap (%)"]) if "Gap (%)" in table.columns else pd.DataFrame()
    pos = gap["Gap (%)"].median() if not gap.empty else None
    kpis = [
        ("Rival items repriced", str(cuts + rises), "bad" if cuts else "", f"{cuts} cut · {rises} raised in 26 h"),
        ("New rival offers", str(len(new)), "bad" if len(new) else "", "first seen in the last 26 h"),
        ("Deepest rival discount", f"{deepest['discount_pct']:.0f}%" if deepest is not None else "—", "",
         f"{deepest['Brand']} · {_offer_title(deepest['title'])[:34]}" if deepest is not None else "No percentage offers"),
        ("Pizza Hut vs cheapest rival", f"{pos:+.0f}%" if pos is not None else "—",
         "bad" if (pos or 0) > 0 else "good", "median across matched pizzas"),
    ]
    st.markdown('<div class="kpis">' + "".join(
        f'<div class="kpi"><div class="label">{esc(l)}</div><div class="value {c}">{esc(v)}</div>'
        f'<div class="note">{esc(n)}</div></div>' for l, v, c, n in kpis) + "</div>", unsafe_allow_html=True)
    _stale_notice()

    section("What rivals did in the last 24 hours", "Price moves, new and ended offers, and menu launches "
            "across every rival. Pizza Hut's own changes are left out.")
    what_changed(hours=26, rivals_only=True)

    section("Rival offers live now", "What customers see from each rival today. New offers come first.")
    if rival_promos.empty:
        st.caption("No rival offers were shown in the latest collection.")
    else:
        pick = st.pills("Rival", ["All", *[b for b in rivals if b in set(rival_promos["Brand"])]], default="All",
                        key="w_rival") or "All"
        life = {(r.Brand, r.Platform, r.title): (r.status, r.running_days) for r in status.itertuples()} if not status.empty else {}
        rows = []
        src = rival_promos if pick == "All" else rival_promos[rival_promos["Brand"] == pick]
        for (brand, platform), grp in src.groupby(["Brand", "Platform"]):
            for r in _promo_rows(grp):
                tag = _offer_tag(life, brand, platform, r["name"])
                r["tag"] = f"{brand} · {tag}"
                r["_new"] = tag == "New today"
                rows.append(r)
        rows.sort(key=lambda r: (not r["_new"], r["image_url"] is None, -((r["was"] or 0) - (r["price"] or 0))))
        food_cards(rows, limit=len(rows) if st.toggle("Show every offer", key="w_all") else 12)
        st.caption(f"{len(rows)} offers across {src['Brand'].nunique()} rival(s).")

    section("Rival scoreboard", "How hard each rival is pushing, and how far Pizza Hut sits from it on matched pizzas.")
    from src.live.decisions import discount_depth
    dd = discount_depth(menu).set_index("Brand") if not menu.empty else pd.DataFrame()
    sb = []
    for b in rivals:
        c = comparison(menu, brands=[PH, b])
        g = c["Gap (%)"].median() if not c.empty and "Gap (%)" in c else None
        f = fees[fees["Brand"] == b] if not fees.empty else fees
        sb.append({"Rival": b,
                   "Pizza Hut vs rival (median %)": g,
                   "Offers live": _offer_count(rival_promos[rival_promos["Brand"] == b]) if not rival_promos.empty else 0,
                   "New in 26 h": int((new["Brand"] == b).sum()) if not new.empty else 0,
                   "Menu on sale %": float(dd.loc[b, "Share of menu on sale %"]) if b in dd.index else None,
                   "Deepest discount %": float(dd.loc[b, "Deepest discount %"]) if b in dd.index else None,
                   "Lowest delivery fee": f["delivery_fee"].min() if not f.empty else None,
                   "Matched pizzas": len(c) if not c.empty else 0})
    sbdf = pd.DataFrame(sb).sort_values("Pizza Hut vs rival (median %)", ascending=False, na_position="last")
    st.dataframe(sbdf, hide_index=True, width="stretch", column_config={
        "Pizza Hut vs rival (median %)": st.column_config.NumberColumn(format="%+.0f%%",
            help="Positive: Pizza Hut is dearer than this rival on the pizzas both sell."),
        "Menu on sale %": st.column_config.NumberColumn(format="%.0f%%"),
        "Deepest discount %": st.column_config.NumberColumn(format="%.0f%%"),
        "Lowest delivery fee": st.column_config.NumberColumn(format="AED %.2f")})

    section("Where Pizza Hut stands", "Each mark is one brand on one platform — brand websites (circle) and "
            "Talabat (square), same delivery areas. Lowest price a customer pays today for that recipe and size.")
    ph_cols = [c for c in table.columns if c.startswith(PH + " · ")] if not table.empty else []
    pizzas = table[table["compare_key"].str.startswith("pizza|") & table[ph_cols].notna().any(axis=1)] \
        if ph_cols else pd.DataFrame()
    with st.container(border=True):
        if pizzas.empty:
            st.caption("No pizza is matched between Pizza Hut and a competitor yet.")
        else:
            sizes = [s_ for s_ in ("small", "medium", "large") if s_ in set(pizzas["Size"])]
            size = st.radio("Size", sizes, index=sizes.index("medium") if "medium" in sizes else 0,
                            horizontal=True, format_func=str.title, label_visibility="collapsed")
            st.altair_chart(dot_plot(pizzas[pizzas["Size"] == size], height_per_row=46), width="stretch")
            st.caption("● Brand website   ■ Talabat   ·   larger marks are Pizza Hut")
    left, right = st.columns(2, gap="medium")
    with left:
        with st.container(border=True):
            st.markdown('<div class="eyebrow" style="color:var(--muted)">Biggest premiums</div>', unsafe_allow_html=True)
            _rank_list(gap.sort_values("Gap (AED)", ascending=False).head(5) if not gap.empty else gap)
    with right:
        with st.container(border=True):
            label = "Where Pizza Hut wins" if not gap.empty and (gap["Gap (AED)"] <= 0).any() else "Smallest premiums"
            st.markdown(f'<div class="eyebrow" style="color:var(--muted)">{label}</div>', unsafe_allow_html=True)
            _rank_list(gap.sort_values("Gap (AED)").head(5) if not gap.empty else gap)

    section("Rival snapshot", "Lowest medium pizza, offers and delivery charge per rival across every platform.")
    _brand_cards(menu, promos, fees)


def page_hut_offers() -> None:
    page_header("Pizza Hut", "Pizza Hut's live offers",
                "What customers see for Pizza Hut on Talabat right now. Pizza Hut's own site blocks automated "
                "reading, so this is the Talabat view, kept here for reference.")
    promos = _promos()
    ph = promos[promos["Brand"] == PH] if not promos.empty else promos
    if ph.empty:
        st.caption("No Pizza Hut offers were shown in the latest collection.")
        return
    status = _promo_life()
    life = {(r.Brand, r.Platform, r.title): (r.status, r.running_days) for r in status.itertuples()} if not status.empty else {}
    rows = []
    for platform, grp in ph.groupby("Platform"):
        for r in _promo_rows(grp):
            r["tag"] = _offer_tag(life, PH, platform, r["name"])
            rows.append(r)
    st.markdown(f'<div class="sec-sub">{len(rows)} offers live · {", ".join(sorted(ph["area_name"].unique()))}</div>',
                unsafe_allow_html=True)
    food_cards(rows, limit=len(rows))
    ended = status[(status["Brand"] == PH) & (status["status"] == "Ended")] if not status.empty else status
    if not ended.empty:
        section("Recently ended", "Pizza Hut offers that were live earlier and are no longer shown.")
        st.dataframe(ended[["Platform", "title", "first_seen", "ended_at", "running_days"]].rename(columns={
            "title": "Offer", "first_seen": "First seen", "ended_at": "Last seen", "running_days": "Days running"}),
            hide_index=True, width="stretch")


def _offer_count(promos: pd.DataFrame) -> int:
    return len({_offer_title(t) for t in promos["title"]}) if not promos.empty else 0


def _rival_fee_note(rival_fees: pd.DataFrame) -> str:
    if rival_fees.empty or not rival_fees["delivery_fee"].notna().any():
        return ""
    lo, hi = rival_fees["delivery_fee"].min(), rival_fees["delivery_fee"].max()
    return f"Rivals: {fee_text(lo)}" if lo == hi else f"Rivals: {fee_text(lo)} – {fee_text(hi)}"


def _rank_list(rows: pd.DataFrame) -> None:
    if rows.empty:
        st.caption("No matched items yet.")
        return
    out = []
    for r in rows.itertuples():
        g = rows.loc[r.Index, "Gap (AED)"]
        pct = rows.loc[r.Index, "Gap (%)"]
        rival = rows.loc[r.Index, "Cheapest rival"]
        out.append(f'<div class="rank"><div><div class="item">{esc(r.Item)}</div>'
                   f'<div class="meta">vs {esc(rival)}</div></div>'
                   f'<span class="{"chip-up" if g > 0 else "chip-down"}">{g:+.2f} · {pct:+.0f}%</span></div>')
    st.markdown("".join(out), unsafe_allow_html=True)


def _brand_cards(menu: pd.DataFrame, promos: pd.DataFrame, fees: pd.DataFrame) -> None:
    cards = []
    for brand in COMPETITORS:
        m = menu[(menu["Brand"] == brand) & menu["compare_key"].fillna("").str.endswith("|medium")
                 & menu["compare_key"].fillna("").str.startswith("pizza|") & menu["price"].notna()]
        if not m.empty:
            row = m.loc[m["price"].idxmin()]
            cheapest = f"{aed(row['price'])} · {row['Platform']}"
        else:
            cheapest = "—"
        offers = _offer_count(promos[promos["Brand"] == brand]) if not promos.empty else 0
        f = fees[fees["Brand"] == brand] if not fees.empty else fees
        fee_parts = [f"{fee_text(v)} ({p})" for p, v in f.groupby("Platform")["delivery_fee"].min().items()] \
            if not f.empty else []
        mins = f["minimum_order"].dropna() if not f.empty else pd.Series(dtype=float)
        platforms = ", ".join(sorted(menu[menu["Brand"] == brand]["Platform"].unique())) or "—"
        stats = [("Cheapest medium pizza", cheapest), ("Offers live", str(offers)),
                 ("Delivery fee", " · ".join(fee_parts) or "—"),
                 ("Minimum order", min_text(mins.min()) if not mins.empty else "—"),
                 ("Tracked on", platforms)]
        cards.append(
            f'<div class="brand-card"><div class="top" style="background:{BRAND_COLORS[brand]}"></div>'
            f'<div class="inner"><div class="bname">{esc(brand)}</div>'
            + "".join(f'<div class="stat"><span>{esc(k)}</span><span>{esc(v)}</span></div>' for k, v in stats)
            + "</div></div>")
    st.markdown(f'<div class="brands">{"".join(cards)}</div>', unsafe_allow_html=True)


def page_compare() -> None:
    page_header("Price comparison", "Pizza Hut vs. every competitor channel",
                "Same recipe and size on every platform tracked. Lowest price a customer pays today — "
                "cheapest crust, after any discount shown.")
    menu = _menu()
    if menu.empty:
        _empty_state()
        return
    others = st.toggle("Include other chains (" + ", ".join(OTHER_CHAINS) + ")", value=False)
    brands = ALL_BRANDS if others else [PH, *COMPETITORS]
    full = comparison(menu, brands=brands)
    if full.empty:
        st.info("No items are matched across two or more brands.")
        return
    channels = _channels(full)
    rival_channels = [ch for ch in channels if not ch.startswith(PH)]
    c = st.columns([3, 1.3, 1.8])
    chosen = c[0].multiselect("Competitor channels", rival_channels, default=rival_channels)
    sizes = [s_ for s_ in ["small", "medium", "large", "xlarge"] if s_ in set(full["Size"])]
    size = c[1].selectbox("Size", ["All sizes", *sizes], format_func=lambda s_: s_.replace("xlarge", "XL").title())
    kind = c[2].radio("Items", ["Pizzas", "Sides & desserts"], horizontal=True)
    view = comparison(menu, [ch for ch in channels if ch.startswith(PH)] + chosen, brands=brands)
    if not view.empty:
        is_pizza = view["compare_key"].str.startswith("pizza|")
        view = view[is_pizza] if kind == "Pizzas" else view[~is_pizza]
        if size != "All sizes":
            view = view[view["Size"] == size]
    if view.empty:
        st.info("Nothing matched for this selection.")
        return
    with st.container(border=True):
        st.altair_chart(dot_plot(view), width="stretch")
    cols = _table_cols(view)
    st.dataframe(view[cols], hide_index=True, width="stretch", column_config=_money_cols(view[cols]))
    detail = menu[menu["compare_key"].isin(view["compare_key"])][
        ["Brand", "Platform", "area_name", "item_name", "size_label", "crust", "price", "original_price",
         "compare_key"]]
    with st.expander("Exact items behind each price"):
        st.dataframe(detail.sort_values(["compare_key", "Brand", "Platform", "price"]).rename(columns={
            "area_name": "Area", "item_name": "Item", "size_label": "Size", "crust": "Crust",
            "price": "Price", "original_price": "Was", "compare_key": "Match"}), hide_index=True, width="stretch")
    _excel({"Comparison": view[cols], "Items": detail}, "price_comparison.xlsx")


def page_promotions() -> None:
    page_header("Promotions", "What every brand is offering today",
                "Deals and discounts as shown on each platform. An offer drops off as soon as it is withdrawn.")
    promos = _promos()
    if promos.empty:
        _empty_state()
        return
    life = promotion_status()
    status = {(r.Brand, r.Platform, r.title): (r.status, r.running_days) for r in life.itertuples()} \
        if not life.empty else {}
    brands = [b for b in ALL_BRANDS if b in set(promos["Brand"])]
    for tab, brand in zip(st.tabs(brands), brands):
        with tab:
            sub = promos[promos["Brand"] == brand]
            for platform, group in sub.groupby("Platform"):
                rows = _promo_rows(group)
                for r in rows:
                    st_, days_ = status.get((brand, platform, r["name"]), (None, None))
                    r["tag"] = "New today" if st_ == "New" else (f"Running {days_} days" if days_ else platform)
                section(f"{platform}", f"{len(rows)} offers · " + ", ".join(sorted(group["area_name"].unique())))
                food_cards(rows, limit=60)
                codes = group.dropna(subset=["promo_code"])
                if not codes.empty:
                    with st.expander("Coupon codes and terms"):
                        st.dataframe(codes[["promo_code", "title", "description", "price", "valid_until"]]
                                     .drop_duplicates("promo_code").rename(columns={
                                         "promo_code": "Code", "title": "Offer", "description": "Terms",
                                         "price": "Price", "valid_until": "Valid until"}),
                                     hide_index=True, width="stretch")
    ended = life[life["status"] == "Ended"].sort_values("ended_at", ascending=False) if not life.empty else life
    if not ended.empty:
        section("Recently ended", "Offers that were live earlier and are no longer shown.")
        st.dataframe(ended[["Brand", "Platform", "title", "first_seen", "ended_at", "running_days"]].rename(columns={
            "title": "Offer", "first_seen": "First seen", "ended_at": "Last seen", "running_days": "Days running"}),
            hide_index=True, width="stretch")
    _excel({"Promotions": promos[["Brand", "Platform", "area_name", "title", "description", "price",
                                  "discount_pct", "promo_code", "valid_until", "observed_at"]]}, "promotions.xlsx")


def page_delivery() -> None:
    page_header("Delivery costs", "What customers pay on top of the menu",
                "Delivery fee, minimum order and delivery time per brand and platform, same delivery areas.")
    fees = _fees()
    if fees.empty:
        _empty_state()
        return
    fees = fees.assign(_o=fees["Brand"].map({b: i for i, b in enumerate(ALL_BRANDS)}))
    view = fees.sort_values(["_o", "Platform", "area_name"])
    show = pd.DataFrame({
        "Brand": view["Brand"], "Platform": view["Platform"], "Area": view["area_name"],
        "Delivery fee": view["delivery_fee"].map(fee_text), "Minimum order": view["minimum_order"].map(min_text),
        "Delivery time": view["delivery_eta"]})
    st.dataframe(show, hide_index=True, width="stretch")

    section("Delivered price of the same order", "Menu price × quantity + delivery fee, before promo codes. "
            "Talabat's checkout service fee is not published and is excluded.")
    menu = _menu()
    keys = sorted(k for k in menu["compare_key"].dropna().unique() if k.startswith("pizza|")) if not menu.empty else []
    if not keys:
        return
    c = st.columns([3, 1])
    default = "pizza|pepperoni|medium" if "pizza|pepperoni|medium" in keys else keys[0]
    key = c[0].selectbox("Pizza", keys, index=keys.index(default), format_func=describe_key)
    qty = c[1].number_input("Quantity", 1, 10, 2)
    prices = menu[menu["compare_key"] == key].groupby(["brand_code", "platform_code", "area_name"])["price"].min()
    rows = []
    for f in fees.itertuples():
        price = prices.get((f.brand_code, f.platform_code, f.area_name))
        if price is None or pd.isna(price):
            continue
        fee = f.delivery_fee if pd.notna(f.delivery_fee) else None
        rows.append({"Brand": f.Brand, "Channel": f"{f.Platform} · {f.area_name}", "Items": price * qty,
                     "Delivery": fee, "Total": round(price * qty + fee, 2) if fee is not None else None})
    if rows:
        out = pd.DataFrame(rows).dropna(subset=["Total"]).sort_values("Total")
        out["Group"] = out["Brand"].map(color_group)
        out["Label"] = out["Brand"] + " · " + out["Channel"]
        with st.container(border=True):
            chart = alt.Chart(out).mark_bar(cornerRadiusEnd=4, height=18).encode(
                y=alt.Y("Label:N", sort=list(out["Label"]), title=None,
                        axis=alt.Axis(labelLimit=320, ticks=False, labelColor=INK)),
                x=alt.X("Total:Q", title="Delivered total (AED)"),
                color=brand_color("Group", list(set(out["Group"])), legend=False),
                tooltip=["Brand", "Channel", alt.Tooltip("Items:Q", format=".2f"),
                         alt.Tooltip("Delivery:Q", format=".2f"), alt.Tooltip("Total:Q", format=".2f")])
            text = chart.mark_text(align="left", dx=6, color=INK, fontWeight=600).encode(
                text=alt.Text("Total:Q", format=".2f"), color=alt.value(INK))
            st.altair_chart((chart + text).properties(height=34 * len(out)), width="stretch")


def page_trends() -> None:
    page_header("Price trends", "How prices move over time",
                "Lowest price per brand and platform at every collection. Solid = brand website, dashed = Talabat.")
    menu = _menu()
    keys = sorted(menu["compare_key"].dropna().unique()) if not menu.empty else []
    if not keys:
        _empty_state()
        return
    idx = price_index_history(90)
    if not idx.empty:
        section("Pizza Hut price index", "Median of Pizza Hut's price ÷ the average of Domino's, Papa John's and "
                "Freedom for the same pizza, daily. 100 = level with the rivals' average.")
        with st.container(border=True):
            base = alt.Chart(idx)
            line = base.mark_line(color=BRAND_COLORS[PH], strokeWidth=2.5, point=alt.OverlayMarkDef(
                color=BRAND_COLORS[PH], size=60)).encode(
                x=alt.X("day:T", title=None), y=alt.Y("index:Q", title="Index", scale=alt.Scale(zero=False)),
                tooltip=[alt.Tooltip("day:T", title="Day"), alt.Tooltip("index:Q", format=".0f", title="Index")])
            ref = alt.Chart(pd.DataFrame({"y": [100]})).mark_rule(color="#A8A29E", strokeDash=[4, 4]).encode(y="y:Q")
            st.altair_chart((ref + line).properties(height=240), width="stretch")
    section("Item price history")
    c = st.columns([3, 1])
    default = "pizza|pepperoni|medium" if "pizza|pepperoni|medium" in keys else keys[0]
    key = c[0].selectbox("Item", keys, index=keys.index(default), format_func=describe_key)
    days = c[1].selectbox("Period", [30, 90, 365], index=1, format_func=lambda d: f"Last {d} days")
    hist = _label(pd.DataFrame(store.get_price_history(compare_key=key, days=days)))
    if hist.empty:
        st.info("No history for this item yet.")
        return
    hist["observed_at"] = pd.to_datetime(hist["observed_at"], utc=True)
    series = hist.groupby(["Brand", "Platform", hist["observed_at"].dt.floor("h")])["price"].min().reset_index()
    # Prices are stored when they change; extend each series to now so the current level is visible.
    now = pd.Timestamp.now(tz="UTC").floor("h")
    tails = series.sort_values("observed_at").groupby(["Brand", "Platform"]).tail(1).assign(observed_at=now)
    series = pd.concat([series, tails]).drop_duplicates(["Brand", "Platform", "observed_at"])
    series["Group"] = series["Brand"].map(color_group)
    series["Series"] = series["Brand"] + " · " + series["Platform"]
    chart = alt.Chart(series).mark_line(point=alt.OverlayMarkDef(size=70, filled=True), strokeWidth=2.5,
                                        interpolate="step-after").encode(
        x=alt.X("observed_at:T", title=None),
        y=alt.Y("price:Q", title="Lowest price (AED)", scale=alt.Scale(zero=False)),
        color=brand_color("Group", list(set(series["Group"]))),
        strokeDash=alt.StrokeDash("Platform:N", scale=alt.Scale(domain=["Brand website", "Talabat"],
                                                                 range=[[1, 0], [6, 4]]),
                                  legend=alt.Legend(orient="top", title=None)),
        detail="Series:N",
        tooltip=["Brand", "Platform", alt.Tooltip("price:Q", format=".2f", title="AED"),
                 alt.Tooltip("observed_at:T", title="Collected")])
    with st.container(border=True):
        st.altair_chart(chart.properties(height=400), width="stretch")
    if series["observed_at"].dt.date.nunique() < 2:
        st.caption("Trend lines build up with each collection.")


def page_menus() -> None:
    page_header("Menus", "Full menus, as listed today",
                "Every item exactly as each platform lists it in the latest collection.")
    menu = _menu()
    if menu.empty:
        _empty_state()
        return
    c = st.columns(4)
    brand = c[0].selectbox("Brand", [b for b in ALL_BRANDS if b in set(menu["Brand"])])
    sub = menu[menu["Brand"] == brand]
    platform = c[1].selectbox("Platform", sorted(sub["Platform"].unique()))
    sub = sub[sub["Platform"] == platform]
    area = c[2].selectbox("Area", sorted(sub["area_name"].unique()))
    sub = sub[sub["area_name"] == area]
    query = c[3].text_input("Search", placeholder="e.g. pepperoni")
    if query:
        sub = sub[sub["item_name"].str.contains(query, case=False, na=False)]
    if not sub.empty:
        first = sub.iloc[0]
        st.caption(f"Branch: {first['branch_name'] or '—'} · collected {_fmt_age(first['run_at'])}")
    cols = ["image_url", "category", "item_name", "size_label", "crust", "price", "original_price", "is_available"]
    view = sub[[c_ for c_ in cols if c_ in sub.columns]].rename(columns={
        "image_url": "Photo", "category": "Category", "item_name": "Item", "size_label": "Size", "crust": "Crust",
        "price": "Price", "original_price": "Was", "is_available": "Available"})
    view["Available"] = view["Available"].map({1: "Yes", 0: "No"})
    view["Was"] = view["Was"].map(lambda v: aed(v) if pd.notna(v) else "")
    for col in ("Category", "Size", "Crust"):
        view[col] = view[col].fillna("")
    st.dataframe(view, hide_index=True, width="stretch", height=640, row_height=56,
                 column_config={"Photo": st.column_config.ImageColumn("", width="small"),
                                "Price": st.column_config.NumberColumn(format=MONEY)})
    st.caption(f"{len(view):,} rows")
    _excel({"Menu": view.drop(columns=["Photo"], errors="ignore")},
           f"{brand}_{platform}_{area}_menu.xlsx".replace(" ", "_").replace("'", ""))


def page_coverage() -> None:
    page_header("Coverage & visibility", "How Pizza Hut shows up across the UAE",
                "Talabat's pizza listing in 17 areas across all emirates: where each brand appears, its rating, "
                "delivery fee, minimum order, delivery time and whether the branch is open.")
    li = _label(pd.DataFrame(store.get_latest_listings()))
    if li.empty:
        _empty_state()
        return
    li["Group"] = li["Brand"].map(color_group)
    from src.live.collectors.talabat import MARKET_AREAS
    order = {name: i for i, (_, _, name, _) in enumerate(MARKET_AREAS)}
    li = li.sort_values(["area_name"], key=lambda col: col.map(order).fillna(99))
    areas = list(dict.fromkeys(li["area_name"]))
    ph = li[li["Brand"] == PH]
    rivals = li[li["Brand"].isin(COMPETITORS)]
    best_rival = rivals.groupby("area_name")["rank_position"].min()
    ph_rank = ph.set_index("area_name")["rank_position"]
    ahead = int(sum(1 for a in ph_rank.index if a in best_rival and ph_rank[a] < best_rival[a]))
    kpis = [
        ("Listed in", f"{ph['area_name'].nunique()} / {len(areas)}", "", "Areas where Pizza Hut delivers on Talabat"),
        ("Median position", f"#{ph['rank_position'].median():.0f}" if not ph.empty else "—", "",
         " · ".join(f"{b} #{li[li['Brand'] == b]['rank_position'].median():.0f}"
                    for b in COMPETITORS[:2] if (li["Brand"] == b).any())),
        ("Ahead of all main rivals", f"{ahead} / {len(ph_rank)}", "", "Areas where Pizza Hut is listed first of the four"),
        ("Delivery time", f"{ph['delivery_minutes'].median():.0f} min" if ph["delivery_minutes"].notna().any() else "—",
         "", f"Rivals {rivals['delivery_minutes'].median():.0f} min" if rivals["delivery_minutes"].notna().any() else ""),
    ]
    st.markdown('<div class="kpis" style="margin-top:0;padding:0">' + "".join(
        f'<div class="kpi"><div class="label">{esc(l)}</div><div class="value {c}">{esc(v)}</div>'
        f'<div class="note">{esc(n)}</div></div>' for l, v, c, n in kpis) + "</div>", unsafe_allow_html=True)

    section("Position in the pizza listing", "1 = first pizza restaurant a customer sees in that area. "
            "Talabat varies the order between visits, so read positions as indicative.")
    brands = [b for b in ALL_BRANDS if b in set(li["Brand"])]
    with st.container(border=True):
        heat = alt.Chart(li).mark_rect(cornerRadius=4, stroke="#FFFFFF", strokeWidth=2).encode(
            x=alt.X("Brand:N", sort=brands, title=None, axis=alt.Axis(orient="top", labelAngle=0, labelColor=INK,
                                                                     labelLimit=110)),
            y=alt.Y("area_name:N", sort=areas, title=None, axis=alt.Axis(labelColor=INK)),
            color=alt.Color("rank_position:Q", title="Position", scale=alt.Scale(scheme="blues", reverse=True,
                                                                                 type="log"),
                            legend=None),
            tooltip=["area_name", "Brand", alt.Tooltip("rank_position:Q", title="Position"), "branch_name",
                     alt.Tooltip("rating:Q", title="Rating"), alt.Tooltip("delivery_minutes:Q", title="ETA (min)"),
                     "open_status"])
        text = heat.mark_text(fontWeight=600, fontSize=12).encode(
            text=alt.Text("rank_position:Q", format="d"),
            color=alt.condition(alt.datum.rank_position <= 8, alt.value("#FFFFFF"), alt.value(INK)))
        st.altair_chart((heat + text).properties(height=34 * len(areas)), width="stretch")

    section("Pizza Hut by area")
    view = ph[["area_name", "emirate_code", "branch_name", "open_status", "rank_position", "rating", "delivery_minutes",
               "delivery_fee", "minimum_order", "offer_text"]].rename(columns={
        "area_name": "Area", "emirate_code": "Emirate", "branch_name": "Branch", "open_status": "Status",
        "rank_position": "Position", "rating": "Rating", "delivery_minutes": "ETA (min)",
        "delivery_fee": "Delivery fee", "minimum_order": "Minimum order", "offer_text": "Offer on card"})
    missing = [a for a in areas if a not in set(ph["area_name"])]
    st.dataframe(view.dropna(axis=1, how="all"), hide_index=True, width="stretch",
                 column_config={"Delivery fee": st.column_config.NumberColumn(format=MONEY),
                                "Minimum order": st.column_config.NumberColumn(format=MONEY)})
    if missing:
        st.caption("Pizza Hut not found in the Talabat pizza listing for: " + ", ".join(missing) + ".")

    hist = _label(pd.DataFrame(store.get_listing_history(90)))
    if not hist.empty and pd.to_datetime(hist["observed_at"], utc=True).dt.date.nunique() > 1:
        section("Ratings over time", "Average Talabat rating across the scanned areas.")
        hist = hist[hist["Brand"].isin([PH, *COMPETITORS])]
        hist["day"] = pd.to_datetime(hist["observed_at"], utc=True).dt.floor("D")
        r = hist.groupby(["day", "Brand"])["rating"].mean().reset_index()
        with st.container(border=True):
            st.altair_chart(alt.Chart(r).mark_line(point=True, strokeWidth=2.5).encode(
                x=alt.X("day:T", title=None), y=alt.Y("rating:Q", title="Rating", scale=alt.Scale(zero=False)),
                color=brand_color("Brand", list(set(r["Brand"]))),
                tooltip=["Brand", alt.Tooltip("rating:Q", format=".2f"), "day:T"]).properties(height=300),
                width="stretch")


def page_briefing() -> None:
    from src.live.briefing import build, render_html
    page_header("Morning briefing", "Today's briefing",
                "Exactly what subscribers receive by email each morning.")
    briefing_signup()
    with st.spinner("Building today's briefing…"):
        doc = render_html(build())
    st.html(doc)  # sanitised render; every dynamic value is already HTML-escaped


def page_status() -> None:
    page_header("Data status", "Collection health",
                "Every automated collection, including sources that refused access. Raw responses kept 45 days.")
    src = _sources()
    if src.empty:
        st.info("No collection has run against this database yet.")
        return
    view = src[["Brand", "Platform", "area_name", "branch_name", "last_status", "last_success_at", "last_items",
                "last_promos", "last_error"]].copy()
    view["last_success_at"] = view["last_success_at"].map(_fmt_age)
    st.dataframe(view.rename(columns={"area_name": "Area", "branch_name": "Branch", "last_status": "Last result",
                                      "last_success_at": "Last success", "last_items": "Rows",
                                      "last_promos": "Offers", "last_error": "Detail"}),
                 hide_index=True, width="stretch")
    log = _label(pd.DataFrame(store.get_run_log(300)))
    section("Run log")
    st.dataframe(log[["id", "started_at", "Brand", "Platform", "area_name", "status", "items_count",
                      "promos_count", "http_status", "error", "raw_sha256"]],
                 hide_index=True, width="stretch", height=360)
    run_id = st.number_input("Raw source response for run id", min_value=0, step=1, value=0)
    if run_id:
        raw = store.get_raw_snapshot(int(run_id))
        if raw is None:
            st.caption("No raw response retained for that run.")
        else:
            st.download_button(f"Download raw response ({len(raw):,} bytes)", raw, file_name=f"run_{run_id}.txt")


PAGES = {
    "Competitor watch": page_watch,
    "Morning briefing": page_briefing,
    "Pizza Hut offers": page_hut_offers,
    "Price comparison": page_compare,
    "Coverage & visibility": page_coverage,
    "Promotions": page_promotions,
    "Delivery costs": page_delivery,
    "Price trends": page_trends,
    "Menus": page_menus,
    "Data status": page_status,
}
