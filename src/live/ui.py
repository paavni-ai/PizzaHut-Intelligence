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
from src.live.matching import describe_key

PH = "Pizza Hut"
COMPETITORS = ["Domino's", "Papa John's", "Freedom Pizza"]
# Validated categorical palette (CVD-safe across all pairs); Pizza Hut red anchors the set.
BRAND_COLORS = {PH: "#C8102E", "Domino's": "#2a78d6", "Papa John's": "#1baf7a", "Freedom Pizza": "#eda100"}
PLATFORM_LABELS = {"talabat": "Talabat", "direct": "Brand website"}
SIZE_ORDER = {"personal": -1, "small": 0, "medium": 1, "large": 2, "xlarge": 3}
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
def _label(df: pd.DataFrame) -> pd.DataFrame:
    if not df.empty:
        df["Brand"] = df["brand_code"].map(store.BRANDS).fillna(df["brand_code"])
        df["Platform"] = df["platform_code"].map(PLATFORM_LABELS).fillna(df["platform_code"].map(store.PLATFORMS))
    return df


@st.cache_data(ttl=300, show_spinner=False)
def _menu() -> pd.DataFrame:
    return _label(pd.DataFrame(store.get_latest_menu()))


@st.cache_data(ttl=300, show_spinner=False)
def _fees() -> pd.DataFrame:
    return _label(pd.DataFrame(store.get_latest_fees()))


@st.cache_data(ttl=300, show_spinner=False)
def _promos() -> pd.DataFrame:
    return _label(pd.DataFrame(store.get_latest_promotions()))


@st.cache_data(ttl=300, show_spinner=False)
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
def channel_name(brand: str, platform: str) -> str:
    return f"{brand} · {PLATFORM_LABELS.get(platform, platform)}"


CHANNEL_ORDER = [channel_name(b, p) for b in [PH, *COMPETITORS] for p in ("direct", "talabat")]


def comparison(menu: pd.DataFrame, channels: Optional[list[str]] = None) -> pd.DataFrame:
    """One row per matched item; one column per brand x platform with the lowest price charged there today.
    The gap is Pizza Hut's lowest available price vs the cheapest competitor channel."""
    df = menu[menu["compare_key"].notna() & menu["price"].notna()]
    if df.empty:
        return pd.DataFrame()
    df = df.assign(Channel=[channel_name(b, p) for b, p in zip(df["Brand"], df["platform_code"])])
    if channels is not None:
        df = df[df["Channel"].isin(channels)]
    if df.empty:
        return pd.DataFrame()
    pivot = df.pivot_table(index="compare_key", columns="Channel", values="price", aggfunc="min")
    pivot = pivot[[c for c in CHANNEL_ORDER if c in pivot.columns]]
    brands_present = pivot.notna().T.groupby(lambda c: c.split(" · ")[0]).any().T
    pivot = pivot[brands_present.sum(axis=1) >= 2]
    if pivot.empty:
        return pd.DataFrame()
    out = pivot.reset_index()
    out.insert(1, "Item", out["compare_key"].map(describe_key))
    parts = out["compare_key"].str.split("|")
    out["Size"] = parts.map(lambda p: p[2] if len(p) > 2 else "")
    out["_order"] = out["Size"].map(SIZE_ORDER).fillna(9)
    out = out.sort_values(["_order", "Item"]).drop(columns="_order").reset_index(drop=True)
    ph_cols = [c for c in out.columns if c.startswith(PH + " · ")]
    rival_cols = [c for c in CHANNEL_ORDER if c in out.columns and not c.startswith(PH + " · ")]
    if ph_cols and rival_cols:
        out["Pizza Hut"] = out[ph_cols].min(axis=1)
        cheapest = out[rival_cols].min(axis=1)
        out["Cheapest rival"] = out[rival_cols].idxmin(axis=1, skipna=True)
        out["Gap (AED)"] = (out["Pizza Hut"] - cheapest).round(2)
        out["Gap (%)"] = ((out["Pizza Hut"] / cheapest - 1) * 100).round(1)
    return out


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


def dot_plot(table: pd.DataFrame, height_per_row: int = 30) -> alt.LayerChart:
    """One row per item, one mark per brand x platform. Colour = brand, shape = platform;
    Pizza Hut marks are larger. Grey rule spans the market's price range for the item."""
    channels = _channels(table)
    long = table.melt(id_vars=["Item"], value_vars=channels, var_name="Channel", value_name="AED").dropna()
    long["Brand"] = long["Channel"].str.split(" · ").str[0]
    long["Platform"] = long["Channel"].str.split(" · ").str[1]
    brands = [b for b in [PH, *COMPETITORS] if b in set(long["Brand"])]
    order = list(table["Item"])
    y = alt.Y("Item:N", sort=order, title=None, axis=alt.Axis(labelLimit=260, ticks=False, grid=False,
                                                               labelColor=INK, labelFontSize=12.5))
    rule = alt.Chart(long).mark_rule(color="#E7DFD3", strokeWidth=3, strokeCap="round").encode(
        y=y, x=alt.X("min(AED):Q"), x2="max(AED):Q")
    marks = alt.Chart(long).mark_point(filled=True, opacity=1, stroke="#FFFFFF", strokeWidth=1.5).encode(
        y=y,
        x=alt.X("AED:Q", title="Price (AED)", scale=alt.Scale(zero=False, nice=True),
                axis=alt.Axis(grid=True, tickCount=8)),
        color=alt.Color("Brand:N", scale=alt.Scale(domain=brands, range=[BRAND_COLORS[b] for b in brands]),
                        legend=alt.Legend(orient="top", title=None, direction="horizontal")),
        shape=alt.Shape("Platform:N", scale=alt.Scale(domain=["Brand website", "Talabat"],
                                                      range=["circle", "square"]),
                        legend=alt.Legend(orient="top", title=None, direction="horizontal")),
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
# Pages
# ---------------------------------------------------------------------------
def page_overview() -> None:
    menu, fees, promos = _menu(), _fees(), _promos()
    if menu.empty or PH not in set(menu["Brand"]):
        page_header("Market pulse", "Pizza Hut vs. the market", _updated_line())
        _empty_state()
        return
    table = comparison(menu)
    ph_menu = menu[menu["Brand"] == PH]
    photos = (ph_menu[ph_menu["image_url"].notna() & (ph_menu["kind"] == "pizza")]
              .drop_duplicates("item_name")["image_url"].head(3).tolist()) if "image_url" in ph_menu else []
    plates = "".join(f'<img loading="lazy" src="{esc(u)}" alt="">' for u in photos)
    st.markdown(
        f'<div class="hero"><div><div class="eyebrow">Market pulse · Dubai</div>'
        f'<h1>How Pizza Hut prices up against the UAE pizza market</h1>'
        f'<p>{esc(_updated_line())}</p></div><div class="plates">{plates}</div></div>', unsafe_allow_html=True)

    ph_promos = promos[promos["Brand"] == PH] if not promos.empty else promos
    ph_fees = fees[fees["Brand"] == PH] if not fees.empty else fees
    rival_fees = fees[fees["Brand"] != PH] if not fees.empty else fees
    gap = table.dropna(subset=["Gap (%)"]) if "Gap (%)" in table.columns else pd.DataFrame()
    pos = gap["Gap (%)"].median() if not gap.empty else None
    kpis = [
        ("Price position", f"{pos:+.0f}%" if pos is not None else "—", "bad" if (pos or 0) > 0 else "good",
         "Median vs cheapest rival, any platform"),
        ("Cheapest in market", f"{int((gap['Gap (AED)'] <= 0).sum())} / {len(gap)}" if not gap.empty else "—", "",
         "Matched pizzas where Pizza Hut is lowest"),
        ("Live offers", str(_offer_count(ph_promos)), "", "Pizza Hut offers running today"),
        ("Delivery fee", fee_text(ph_fees["delivery_fee"].dropna().min()) if not ph_fees.empty
         and ph_fees["delivery_fee"].notna().any() else "—", "",
         _rival_fee_note(rival_fees)),
    ]
    st.markdown('<div class="kpis">' + "".join(
        f'<div class="kpi"><div class="label">{esc(l)}</div><div class="value {c}">{esc(v)}</div>'
        f'<div class="note">{esc(n)}</div></div>' for l, v, c, n in kpis) + "</div>", unsafe_allow_html=True)
    _stale_notice()

    # Offers
    section("Pizza Hut offers today", "Live deals and discounts customers see right now.")
    if ph_promos.empty:
        st.caption("No Pizza Hut offers were shown in the latest collection.")
    else:
        food_cards(_promo_rows(ph_promos), limit=8)

    # Position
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

    # Competitors
    section("Competitor snapshot", "Lowest medium pizza, offers and delivery charge per rival across every platform.")
    _brand_cards(menu, promos, fees)

    changes = pd.DataFrame(store.get_price_changes())
    if not changes.empty:
        section("Price moves", "Items whose price changed since the previous collection.")
        changes = _label(changes)
        changes["Change"] = (changes["current_price"] - changes["previous_price"]).round(2)
        st.dataframe(changes[["Brand", "Platform", "item_name", "size_label", "previous_price", "current_price",
                              "Change"]].rename(columns={"item_name": "Item", "size_label": "Size",
                                                         "previous_price": "Before", "current_price": "Now"}),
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
    full = comparison(menu)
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
    view = comparison(menu, [ch for ch in channels if ch.startswith(PH)] + chosen)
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
    brands = [b for b in [PH, *COMPETITORS] if b in set(promos["Brand"])]
    for tab, brand in zip(st.tabs(brands), brands):
        with tab:
            sub = promos[promos["Brand"] == brand]
            for platform, group in sub.groupby("Platform"):
                rows = _promo_rows(group)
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
    _excel({"Promotions": promos[["Brand", "Platform", "area_name", "title", "description", "price",
                                  "discount_pct", "promo_code", "valid_until", "observed_at"]]}, "promotions.xlsx")


def page_delivery() -> None:
    page_header("Delivery costs", "What customers pay on top of the menu",
                "Delivery fee, minimum order and delivery time per brand and platform, same delivery areas.")
    fees = _fees()
    if fees.empty:
        _empty_state()
        return
    fees = fees.assign(_o=fees["Brand"].map({b: i for i, b in enumerate([PH, *COMPETITORS])}))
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
        brands = [b for b in [PH, *COMPETITORS] if b in set(out["Brand"])]
        out["Label"] = out["Brand"] + " · " + out["Channel"]
        with st.container(border=True):
            chart = alt.Chart(out).mark_bar(cornerRadiusEnd=4, height=18).encode(
                y=alt.Y("Label:N", sort=list(out["Label"]), title=None,
                        axis=alt.Axis(labelLimit=320, ticks=False, labelColor=INK)),
                x=alt.X("Total:Q", title="Delivered total (AED)"),
                color=alt.Color("Brand:N", scale=alt.Scale(domain=brands, range=[BRAND_COLORS[b] for b in brands]),
                                legend=None),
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
    brands = [b for b in [PH, *COMPETITORS] if b in set(series["Brand"])]
    chart = alt.Chart(series).mark_line(point=alt.OverlayMarkDef(size=70, filled=True), strokeWidth=2.5,
                                        interpolate="step-after").encode(
        x=alt.X("observed_at:T", title=None),
        y=alt.Y("price:Q", title="Lowest price (AED)", scale=alt.Scale(zero=False)),
        color=alt.Color("Brand:N", scale=alt.Scale(domain=brands, range=[BRAND_COLORS[b] for b in brands]),
                        legend=alt.Legend(orient="top", title=None)),
        strokeDash=alt.StrokeDash("Platform:N", scale=alt.Scale(domain=["Brand website", "Talabat"],
                                                                 range=[[1, 0], [6, 4]]),
                                  legend=alt.Legend(orient="top", title=None)),
        detail="Platform:N",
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
    brand = c[0].selectbox("Brand", [b for b in [PH, *COMPETITORS] if b in set(menu["Brand"])])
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
    "Overview": page_overview,
    "Price comparison": page_compare,
    "Promotions": page_promotions,
    "Delivery costs": page_delivery,
    "Price trends": page_trends,
    "Menus": page_menus,
    "Data status": page_status,
}
