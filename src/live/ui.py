"""Pizza Hut UAE market intelligence — Streamlit pages over automatically collected data."""
from __future__ import annotations

import html
import io
from datetime import datetime, timezone
from typing import Any, Optional

import altair as alt
import pandas as pd
import streamlit as st

from src.live import store
from src.live.matching import describe_key

PH = "Pizza Hut"
COMPETITORS = ["Domino's", "Papa John's", "Freedom Pizza"]
# Validated categorical palette (CVD-safe, all pairs): Pizza Hut red anchors the set.
BRAND_COLORS = {PH: "#C8102E", "Domino's": "#2a78d6", "Papa John's": "#1baf7a", "Freedom Pizza": "#eda100"}
PLATFORM_LABELS = {"talabat": "Talabat", "direct": "Brand website"}
SIZE_ORDER = {"personal": -1, "small": 0, "medium": 1, "large": 2, "xlarge": 3}
FRESH_HOURS = 30
MONEY = "AED %.2f"


# ---------------------------------------------------------------------------
# Styling
# ---------------------------------------------------------------------------
def apply_styles() -> None:
    st.markdown(
        """
        <style>
        #MainMenu, footer, [data-testid="stDecoration"] {visibility: hidden; height: 0;}
        .block-container {padding-top: 2rem; max-width: 1280px;}
        .ph-title {font-size: 1.7rem; font-weight: 700; margin: 0; color: #111827; letter-spacing: -0.01em;}
        .ph-sub {color: #6B7280; font-size: 0.92rem; margin: 0.2rem 0 1.4rem 0;}
        .ph-kpi {border: 1px solid #E5E7EB; border-radius: 10px; padding: 14px 16px; background: #FFFFFF; height: 100%;}
        .ph-kpi .label {font-size: 0.76rem; color: #6B7280; text-transform: uppercase; letter-spacing: 0.05em;}
        .ph-kpi .value {font-size: 1.65rem; font-weight: 700; color: #111827; margin-top: 4px;}
        .ph-kpi .note {font-size: 0.82rem; color: #6B7280; margin-top: 2px;}
        .ph-section {font-size: 1.05rem; font-weight: 650; color: #111827; margin: 1.8rem 0 0.2rem 0;}
        .ph-caption {color: #6B7280; font-size: 0.85rem; margin-bottom: 0.6rem;}
        .ph-offer {border-left: 3px solid #C8102E; padding: 8px 12px; margin-bottom: 8px; background: #FAFAFA; border-radius: 4px;}
        .ph-offer .t {font-weight: 600; color: #111827;}
        .ph-offer .d {font-size: 0.85rem; color: #4B5563;}
        [data-testid="stSidebar"] {border-right: 1px solid #E5E7EB;}
        </style>
        """,
        unsafe_allow_html=True,
    )


def page_header(title: str, subtitle: str) -> None:
    st.markdown(f'<p class="ph-title">{html.escape(title)}</p><p class="ph-sub">{html.escape(subtitle)}</p>',
                unsafe_allow_html=True)


def section(title: str, caption: Optional[str] = None) -> None:
    st.markdown(f'<p class="ph-section">{html.escape(title)}</p>', unsafe_allow_html=True)
    if caption:
        st.markdown(f'<p class="ph-caption">{html.escape(caption)}</p>', unsafe_allow_html=True)


def kpi(col, label: str, value: str, note: str = "") -> None:
    col.markdown(
        f'<div class="ph-kpi"><div class="label">{html.escape(label)}</div>'
        f'<div class="value">{html.escape(value)}</div><div class="note">{html.escape(note)}</div></div>',
        unsafe_allow_html=True)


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
    newest = src["last_success_at"].dropna().max()
    menu = _menu()
    areas = " & ".join(sorted(menu["area_name"].unique())) if not menu.empty else ""
    return f"Updated {_fmt_age(newest)} · {areas} · refreshed automatically twice daily"


def _empty_state() -> None:
    st.info("No collected data is available yet for this view. Collection runs automatically twice daily; "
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


def comparison(menu: pd.DataFrame, platforms: Optional[list[str]] = None) -> pd.DataFrame:
    """One row per matched item; one column per brand x platform with the lowest price charged there today.

    Pizza Hut is compared against every competitor channel; the gap is Pizza Hut's
    lowest available price vs the cheapest competitor channel.
    """
    df = menu[menu["compare_key"].notna() & menu["price"].notna()]
    if platforms:
        df = df[df["platform_code"].isin(platforms)]
    if df.empty:
        return pd.DataFrame()
    df = df.assign(Channel=[channel_name(b, p) for b, p in zip(df["Brand"], df["platform_code"])])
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
        ph_price = out[ph_cols].min(axis=1)
        cheapest = out[rival_cols].min(axis=1)
        out["Cheapest rival"] = out[rival_cols].idxmin(axis=1, skipna=True)
        out["Gap (AED)"] = (ph_price - cheapest).round(2)
        out["Gap (%)"] = ((ph_price / cheapest - 1) * 100).round(1)
    return out


def _channels(df: pd.DataFrame) -> list[str]:
    return [c for c in CHANNEL_ORDER if c in df.columns]


def _money_cols(df: pd.DataFrame) -> dict:
    cfg = {c: st.column_config.NumberColumn(c, format=MONEY) for c in _channels(df)}
    if "Gap (AED)" in df.columns:
        cfg["Gap (AED)"] = st.column_config.NumberColumn("Pizza Hut vs cheapest rival (AED)", format="%+.2f")
        cfg["Gap (%)"] = st.column_config.NumberColumn("Gap %", format="%+.1f%%")
    return cfg


def dot_plot(table: pd.DataFrame, height_per_row: int = 32) -> alt.LayerChart:
    """Dot plot: one row per item, one mark per brand x platform.
    Colour = brand, shape = platform (circle website, square Talabat); Pizza Hut marks are larger."""
    channels = _channels(table)
    long = table.melt(id_vars=["Item"], value_vars=channels, var_name="Channel", value_name="AED").dropna()
    long["Brand"] = long["Channel"].str.split(" · ").str[0]
    long["Platform"] = long["Channel"].str.split(" · ").str[1]
    brands = [b for b in [PH, *COMPETITORS] if b in set(long["Brand"])]
    order = list(table["Item"])
    y = alt.Y("Item:N", sort=order, title=None, axis=alt.Axis(labelLimit=260, domain=False, ticks=False))
    rule = alt.Chart(long).mark_rule(color="#D1D5DB", strokeWidth=2).encode(
        y=y, x=alt.X("min(AED):Q"), x2="max(AED):Q")
    marks = alt.Chart(long).mark_point(filled=True, opacity=1, stroke="#FFFFFF", strokeWidth=1.5).encode(
        y=y,
        x=alt.X("AED:Q", title="Price (AED)", scale=alt.Scale(zero=False),
                axis=alt.Axis(grid=True, gridColor="#F1F1F1", domain=False)),
        color=alt.Color("Brand:N", scale=alt.Scale(domain=brands, range=[BRAND_COLORS[b] for b in brands]),
                        legend=alt.Legend(orient="top", title=None)),
        shape=alt.Shape("Platform:N", scale=alt.Scale(domain=["Brand website", "Talabat"],
                                                      range=["circle", "square"]),
                        legend=alt.Legend(orient="top", title=None)),
        size=alt.condition(alt.datum.Brand == PH, alt.value(240), alt.value(110)),
        tooltip=["Item", "Brand", "Platform", alt.Tooltip("AED:Q", format=".2f", title="Price (AED)")])
    return (rule + marks).properties(height=max(220, height_per_row * len(order))).configure_view(stroke=None)


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------
def page_overview() -> None:
    page_header("Pizza Hut vs. the market", _updated_line())
    _stale_notice()
    menu, fees, promos = _menu(), _fees(), _promos()
    if menu.empty or PH not in set(menu["Brand"]):
        _empty_state()
        return

    table = comparison(menu)
    ph_promos = promos[promos["Brand"] == PH] if not promos.empty else promos
    ph_fees = fees[fees["Brand"] == PH] if not fees.empty else fees
    rival_fees = fees[(fees["Brand"] != PH) & (fees["platform_code"] == "talabat")] if not fees.empty else fees

    c = st.columns(4)
    gap = table.dropna(subset=["Gap (%)"]) if "Gap (%)" in table.columns else pd.DataFrame()
    if not gap.empty:
        kpi(c[0], "Price position", f"{gap['Gap (%)'].median():+.1f}%",
            "Median vs cheapest rival on any platform")
        kpi(c[1], "Cheapest in market", f"{int((gap['Gap (AED)'] <= 0).sum())} of {len(gap)}",
            "Matched items where Pizza Hut is lowest")
    else:
        kpi(c[0], "Price position", "—", "No matched items yet")
        kpi(c[1], "Cheapest in market", "—", "")
    kpi(c[2], "Pizza Hut live offers", f"{ph_promos['title'].nunique() if not ph_promos.empty else 0}",
        ("On " + " & ".join(sorted(ph_promos["Platform"].unique())) + " today") if not ph_promos.empty else "")
    if not ph_fees.empty and ph_fees["delivery_fee"].notna().any():
        rival = rival_fees["delivery_fee"].dropna() if not rival_fees.empty else pd.Series(dtype=float)
        note = f"Rivals on Talabat: AED {rival.min():.2f}–{rival.max():.2f}" if not rival.empty else ""
        kpi(c[3], "Pizza Hut delivery fee", f"AED {ph_fees['delivery_fee'].dropna().min():.2f}", note)
    else:
        kpi(c[3], "Pizza Hut delivery fee", "—", "")

    section("Price position by pizza — every platform",
            "Each mark is one brand on one platform: brand websites (circle) and Talabat (square), same "
            "delivery areas. Lowest price a customer pays today for that recipe and size — cheapest crust, "
            "after any discount shown. Larger marks are Pizza Hut.")
    ph_cols = [c for c in table.columns if c.startswith(PH + " · ")] if not table.empty else []
    pizzas = table[table["compare_key"].str.startswith("pizza|") & table[ph_cols].notna().any(axis=1)] \
        if ph_cols else pd.DataFrame()
    if pizzas.empty:
        st.info("No pizza is matched between Pizza Hut and a competitor in the latest Talabat data.")
    else:
        st.altair_chart(dot_plot(pizzas), width="stretch")
        cols = ["Item", *_channels(table)] + [c for c in ("Cheapest rival", "Gap (AED)", "Gap (%)") if c in table.columns]
        with st.expander("Table view"):
            st.dataframe(table[cols], hide_index=True, width="stretch", column_config=_money_cols(table[cols]))

    left, right = st.columns([3, 2], gap="large")
    with left:
        section("Pizza Hut offers live today")
        if ph_promos.empty:
            st.caption("No Pizza Hut offers were shown in the latest collection.")
        else:
            for p in ph_promos.drop_duplicates("title").head(8).itertuples():
                desc = p.description if isinstance(p.description, str) else ""
                st.markdown(f'<div class="ph-offer"><div class="t">{html.escape(p.title)}</div>'
                            f'<div class="d">{html.escape(desc[:160])}</div></div>', unsafe_allow_html=True)
    with right:
        section("Competitor offers live today")
        rivals = promos[promos["Brand"] != PH] if not promos.empty else promos
        if rivals.empty:
            st.caption("No competitor offers in the latest collection.")
        else:
            counts = rivals.groupby("Brand")["title"].nunique()
            for brand in COMPETITORS:
                if brand in counts:
                    st.markdown(f"**{brand}** — {counts[brand]} offers")
            st.caption("Full details on the Promotions page.")

    changes = pd.DataFrame(store.get_price_changes())
    if not changes.empty:
        section("Price changes since the previous collection")
        changes = _label(changes)
        changes["Change"] = (changes["current_price"] - changes["previous_price"]).round(2)
        st.dataframe(changes[["Brand", "Platform", "item_name", "size_label", "previous_price", "current_price",
                              "Change"]].rename(columns={"item_name": "Item", "size_label": "Size",
                                                         "previous_price": "Before", "current_price": "Now"}),
                     hide_index=True, width="stretch")


def page_compare() -> None:
    page_header("Price comparison", "Pizza Hut against every competitor on every platform tracked, "
                                    "for the same recipe and size.")
    menu = _menu()
    if menu.empty:
        _empty_state()
        return
    table = comparison(menu)
    if table.empty:
        st.info("No items are matched across two or more brands.")
        return
    c = st.columns([3, 1.4, 2])
    channels = _channels(table)
    rivals = c[0].multiselect("Competitor channels", [ch for ch in channels if not ch.startswith(PH)],
                              default=[ch for ch in channels if not ch.startswith(PH)])
    sizes = [s_ for s_ in ["small", "medium", "large", "xlarge"] if s_ in set(table["Size"])]
    size = c[1].selectbox("Size", ["All sizes", *sizes], format_func=lambda s_: s_.replace("xlarge", "XL").title())
    kind = c[2].radio("Items", ["Pizzas", "Sides & desserts"], horizontal=True)
    keep = [ch for ch in channels if ch.startswith(PH)] + rivals
    view = comparison(menu.assign(_ch=[channel_name(b, p) for b, p in zip(menu["Brand"], menu["platform_code"])])
                      .loc[lambda d: d["_ch"].isin(keep)].drop(columns="_ch"))
    if view.empty:
        st.info("Nothing matched for this selection.")
        return
    is_pizza = view["compare_key"].str.startswith("pizza|")
    view = view[is_pizza] if kind == "Pizzas" else view[~is_pizza]
    if size != "All sizes":
        view = view[view["Size"] == size]
    if view.empty:
        st.info("Nothing matched for this selection.")
        return
    st.altair_chart(dot_plot(view), width="stretch")
    cols = ["Item", *_channels(view)] + [c_ for c_ in ("Cheapest rival", "Gap (AED)", "Gap (%)") if c_ in view.columns]
    st.dataframe(view[cols], hide_index=True, width="stretch", column_config=_money_cols(view[cols]))
    detail = menu[menu["compare_key"].isin(view["compare_key"])][
        ["Brand", "Platform", "area_name", "item_name", "size_label", "crust", "price", "original_price",
         "compare_key"]]
    with st.expander("Exact items behind each price"):
        st.dataframe(detail.sort_values(["compare_key", "Brand", "Platform", "price"]).rename(columns={
            "area_name": "Area", "item_name": "Item", "size_label": "Size", "crust": "Crust",
            "price": "Price", "original_price": "Was", "compare_key": "Match"}), hide_index=True, width="stretch")
    st.caption("Pizza Hut's own website only serves visitors located in the UAE; Pizza Hut prices come from "
               "Talabat until it can be read.")
    _excel({"Comparison": view[cols], "Items": detail}, "price_comparison.xlsx")


def page_promotions() -> None:
    page_header("Promotions", "Offers each brand shows today. An offer drops off as soon as it is withdrawn.")
    promos = _promos()
    if promos.empty:
        _empty_state()
        return
    brands = [b for b in [PH, *COMPETITORS] if b in set(promos["Brand"])]
    for tab, brand in zip(st.tabs(brands), brands):
        with tab:
            sub = promos[promos["Brand"] == brand]
            for platform, group in sub.groupby("Platform"):
                g = group.drop_duplicates(subset=["title", "price", "promo_code"])
                section(f"{platform} · {len(g)} offers",
                        "Delivery areas: " + ", ".join(sorted(group["area_name"].unique())))
                out = g[["title", "description", "price", "discount_pct", "promo_code", "valid_until"]].rename(
                    columns={"title": "Offer", "description": "Details", "price": "Price",
                             "discount_pct": "Discount %", "promo_code": "Code", "valid_until": "Valid until"})
                st.dataframe(out.dropna(axis=1, how="all"), hide_index=True, width="stretch",
                             column_config={"Price": st.column_config.NumberColumn(format=MONEY)})
    _excel({"Promotions": promos[["Brand", "Platform", "area_name", "title", "description", "price",
                                  "discount_pct", "promo_code", "valid_until", "observed_at"]]}, "promotions.xlsx")


def page_delivery() -> None:
    page_header("Delivery costs", "What a customer pays on top of the menu price, for the same delivery areas.")
    fees = _fees()
    if fees.empty:
        _empty_state()
        return
    fees = fees.assign(_o=fees["Brand"].map({b: i for i, b in enumerate([PH, *COMPETITORS])}))
    view = fees.sort_values(["_o", "Platform", "area_name"])[
        ["Brand", "Platform", "area_name", "delivery_fee", "service_fee", "minimum_order", "delivery_eta"]
    ].rename(columns={"area_name": "Area", "delivery_fee": "Delivery fee", "service_fee": "Service fee",
                      "minimum_order": "Minimum order", "delivery_eta": "Delivery time"})
    st.dataframe(view.dropna(axis=1, how="all"), hide_index=True, width="stretch",
                 column_config={k: st.column_config.NumberColumn(format=MONEY)
                                for k in ("Delivery fee", "Service fee", "Minimum order")})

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
        rows.append({"Brand": f.Brand, "Platform": f.Platform, "Area": f.area_name, "Items": price * qty,
                     "Delivery fee": fee, "Total": round(price * qty + fee, 2) if fee is not None else None,
                     "Meets minimum order": "Yes" if pd.isna(f.minimum_order) or price * qty >= f.minimum_order
                     else "No"})
    if rows:
        out = pd.DataFrame(rows).sort_values("Total", na_position="last")
        st.dataframe(out, hide_index=True, width="stretch",
                     column_config={k: st.column_config.NumberColumn(format=MONEY)
                                    for k in ("Items", "Delivery fee", "Total")})


def page_trends() -> None:
    page_header("Price trends", "Lowest price per brand and platform at every collection. Solid line = brand website, dashed = Talabat.")
    menu = _menu()
    keys = sorted(menu["compare_key"].dropna().unique()) if not menu.empty else []
    if not keys:
        _empty_state()
        return
    c = st.columns([3, 1])
    default = "pizza|pepperoni|medium" if "pizza|pepperoni|medium" in keys else keys[0]
    key = c[0].selectbox("Item", keys, index=keys.index(default), format_func=describe_key)
    days = c[1].selectbox("Period", [30, 90, 365], index=1, format_func=lambda d: f"{d} days")
    hist = _label(pd.DataFrame(store.get_price_history(compare_key=key, days=days)))
    if hist.empty:
        st.info("No history for this item yet.")
        return
    hist["observed_at"] = pd.to_datetime(hist["observed_at"], utc=True)
    series = hist.groupby(["Brand", "Platform", hist["observed_at"].dt.floor("h")])["price"].min().reset_index()
    brands = [b for b in [PH, *COMPETITORS] if b in set(series["Brand"])]
    chart = alt.Chart(series).mark_line(point=alt.OverlayMarkDef(size=64), strokeWidth=2,
                                        interpolate="step-after").encode(
        x=alt.X("observed_at:T", title=None),
        y=alt.Y("price:Q", title="Lowest price (AED)", scale=alt.Scale(zero=False)),
        color=alt.Color("Brand:N", scale=alt.Scale(domain=brands, range=[BRAND_COLORS[b] for b in brands]),
                        legend=alt.Legend(orient="top", title=None)),
        strokeDash=alt.StrokeDash("Platform:N", scale=alt.Scale(domain=["Brand website", "Talabat"],
                                                                 range=[[1, 0], [5, 3]]),
                                  legend=alt.Legend(orient="top", title=None)),
        detail="Platform:N",
        tooltip=["Brand", "Platform", alt.Tooltip("price:Q", format=".2f", title="AED"),
                 alt.Tooltip("observed_at:T", title="Collected")])
    st.altair_chart(chart.properties(height=380).configure_view(stroke=None), width="stretch")
    if series["observed_at"].dt.date.nunique() < 2:
        st.caption("Trend lines build up with each collection.")


def page_menus() -> None:
    page_header("Menus", "Complete menus as each platform lists them in the latest collection.")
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
    query = c[3].text_input("Search")
    if query:
        sub = sub[sub["item_name"].str.contains(query, case=False, na=False)]
    if not sub.empty:
        first = sub.iloc[0]
        st.caption(f"Branch: {first['branch_name'] or '—'} · collected {_fmt_age(first['run_at'])}")
    view = sub[["category", "item_name", "size_label", "crust", "price", "original_price", "is_available"]].rename(
        columns={"category": "Category", "item_name": "Item", "size_label": "Size", "crust": "Crust",
                 "price": "Price", "original_price": "Was", "is_available": "Available"})
    view["Available"] = view["Available"].map({1: "Yes", 0: "No"})
    st.dataframe(view, hide_index=True, width="stretch", height=600,
                 column_config={"Price": st.column_config.NumberColumn(format=MONEY),
                                "Was": st.column_config.NumberColumn(format=MONEY)})
    st.caption(f"{len(view):,} rows")
    _excel({"Menu": view}, f"{brand}_{platform}_{area}_menu.xlsx".replace(" ", "_").replace("'", ""))


def page_status() -> None:
    page_header("Data status", "Every automated collection, including sources that refused access. "
                               "Raw responses are retained for 45 days.")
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
