"""Decision workspaces: Decision desk, Basket checkout, Area map, Offer designer, Offers & price moves,
Pilot economics. All inputs come from collected data; finance assumptions are explicit user inputs."""
from __future__ import annotations

import io
from dataclasses import replace
from typing import Any, Optional

import altair as alt
import pandas as pd
import streamlit as st

from src.live import decisions as dc
from src.live import store
from src.live.analysis import PH, label as _label, promotion_status
from src.live.matching import describe_key
from src.live.ui import (BRAND_COLORS, INK, MUTED, _empty_state, _fees, _fmt_age, _menu, _promos, _stale_notice,
                         aed, esc, fee_text, min_text, page_header, section)

RED, GREEN, AMBER = "#C8102E", "#1baf7a", "#eda100"
COMPONENT_COLORS = {"Items": "#A8A29E", "Delivery": AMBER, "Service": "#2a78d6", "Small-order": "#7c5cbf"}


# ---------------------------------------------------------------------------
# Data + shared widgets
# ---------------------------------------------------------------------------
@st.cache_data(ttl=1800, show_spinner=False)
def _listings() -> pd.DataFrame:
    return _label(pd.DataFrame(store.get_latest_listings()))


@st.cache_data(ttl=1800, show_spinner=False)
def _history(days: int = 90) -> pd.DataFrame:
    return _label(pd.DataFrame(store.get_price_history(days=days)))


@st.cache_data(ttl=1800, show_spinner=False)
def _changes(days: int) -> pd.DataFrame:
    return _label(pd.DataFrame(store.get_price_changes(days)))


@st.cache_data(ttl=1800, show_spinner=False)
def _promo_status() -> pd.DataFrame:
    return promotion_status(60)


def _restore(keys: dict[str, Any]) -> None:
    """Fill widget state from the page's share link (?key=value) before widgets are created.
    A value is the list of allowed choices, or `int` / `float` for numeric widgets."""
    for k, spec in keys.items():
        if k in st.session_state or k not in st.query_params:
            continue
        raw = st.query_params[k]
        if isinstance(spec, list):
            if raw in spec:
                st.session_state[k] = raw
        else:
            try:
                st.session_state[k] = int(float(raw)) if spec is int else float(raw)
            except ValueError:
                pass


def _publish(keys: list[str]) -> None:
    for k in keys:
        if k in st.session_state:
            v = st.session_state[k]
            st.query_params[k] = str(v)


def _views(page: str, keys: list[str]) -> None:
    """Saved views (kept for this browser session) + the address bar already carries the share link."""
    store_key = f"views_{page}"
    views: dict[str, dict] = st.session_state.setdefault(store_key, {})
    with st.expander("Saved views and sharing"):
        st.caption("Your inputs are written to the page address, so copying the browser URL shares exactly "
                   "this view. Saved views below last for this browser session.")
        c = st.columns([2, 1, 2, 1])
        name = c[0].text_input("Name this view", key=f"{page}_vname", label_visibility="collapsed",
                               placeholder="Name this view")
        if c[1].button("Save", key=f"{page}_vsave", disabled=not name.strip()):
            views[name.strip()] = {k: st.session_state[k] for k in keys if k in st.session_state}
            st.toast(f"Saved “{name.strip()}”")
        if views:
            pick = c[2].selectbox("Saved views", list(views), key=f"{page}_vpick", label_visibility="collapsed")

            def _load(chosen=None):
                for k, v in views.get(st.session_state.get(f"{page}_vpick"), {}).items():
                    st.session_state[k] = v
            c[3].button("Load", key=f"{page}_vload", on_click=_load)


def _excel(frames: dict[str, pd.DataFrame], filename: str, key: str) -> None:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        for sheet, f in frames.items():
            f.drop(columns=[c for c in f.columns if c in ("Missing", "platform_code")], errors="ignore") \
                .to_excel(w, sheet_name=sheet[:31], index=False)
    st.download_button("Download Excel", buf.getvalue(), file_name=filename, key=key,
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


def _kpi(items: list[tuple]) -> None:
    """Equal-height cards. Optional 4th item is a tone: 'bad' (red) or 'good' (green)."""
    cards = []
    for it in items:
        lab, val, note = it[:3]
        tone = it[3] if len(it) > 3 else ""
        cards.append(f'<div class="kpi {tone}"><div class="label">{esc(lab)}</div>'
                     f'<div class="value {tone}">{esc(val)}</div><div class="note">{esc(note) or "&nbsp;"}</div></div>')
    st.markdown(f'<div class="kpis flat" style="--n:{len(items)}">{"".join(cards)}</div>', unsafe_allow_html=True)


def _need_data(menu: pd.DataFrame) -> bool:
    if menu.empty:
        _empty_state()
        return True
    _stale_notice()
    return False


def _basket_ui(menu: pd.DataFrame, prefix: str) -> tuple[str, dict[str, int]]:
    name = st.selectbox("Basket", [*dc.PRESET_BASKETS, "Custom basket"], key=f"{prefix}_basket")
    if name != "Custom basket":
        basket = dc.PRESET_BASKETS[name]
        st.caption(" + ".join(f"{q}× {describe_key(k)}" for k, q in basket.items()))
        return name, basket
    hut_keys = sorted(menu[(menu["Brand"] == PH) & menu["compare_key"].notna()]["compare_key"].unique())
    picked = st.multiselect("Items (matched across brands)", hut_keys, format_func=describe_key,
                            default=["pizza|pepperoni|medium"] if "pizza|pepperoni|medium" in hut_keys else hut_keys[:1],
                            key=f"{prefix}_custom_items")
    basket = {}
    cols = st.columns(max(len(picked), 1))
    for i, k in enumerate(picked):
        basket[k] = int(cols[i % len(cols)].number_input(describe_key(k), 1, 12, 1, key=f"{prefix}_q_{k}"))
    if any(k.startswith("side|") for k in basket):
        st.caption("Sides are sold in different pack sizes by each brand, so a side total is indicative only.")
    return "Custom basket", basket


def _chart_stack(q: pd.DataFrame) -> alt.LayerChart:
    """Every channel labelled; Pizza Hut's items in red; total printed at the end of each bar."""
    d = q.copy()
    order = list(d.sort_values("Payable")["Channel"])
    long = d.melt(id_vars=["Channel", "Brand"], value_vars=["Items", "Delivery", "Service", "Small-order"],
                  var_name="Part", value_name="AED")
    long = long[long["AED"] > 0].copy()
    long.loc[(long["Part"] == "Items") & (long["Brand"] == PH), "Part"] = "Items · Pizza Hut"
    long["Seq"] = long["Part"].map({"Items": 0, "Items · Pizza Hut": 0, "Delivery": 1, "Service": 2, "Small-order": 3})
    colors = {"Items": "#D6CEC3", "Items · Pizza Hut": RED, "Delivery": AMBER, "Service": "#2a78d6", "Small-order": "#7c5cbf"}
    present = [k for k in colors if k in set(long["Part"])]
    y = alt.Y("Channel:N", sort=order, title=None, axis=alt.Axis(labelLimit=260, labelColor=INK, labelFontSize=12.5,
                                                                  ticks=False, labelOverlap=False, domain=False))
    top = float(d["Payable"].max()) * 1.14
    bars = alt.Chart(long).mark_bar(size=22).encode(
        y=y, x=alt.X("sum(AED):Q", title="Shopper pays (AED)", scale=alt.Scale(domain=[0, top])),
        color=alt.Color("Part:N", scale=alt.Scale(domain=present, range=[colors[k] for k in present]),
                        legend=alt.Legend(orient="top", title=None)),
        order=alt.Order("Seq:Q"), tooltip=["Channel", "Part", alt.Tooltip("AED:Q", format=".2f")])
    totals = alt.Chart(d).mark_text(align="left", dx=6, fontSize=12.5, fontWeight=600, color=INK).encode(
        y=y, x=alt.X("Payable:Q"), text=alt.Text("Payable:Q", format=".2f"))
    return (bars + totals).properties(height=58 * len(order) + 40)


PAGE_REGISTRY: dict[str, Any] = {}   # set by app.py: page title -> st.Page


def _go(page: str) -> None:
    target = PAGE_REGISTRY.get(page)
    if target is not None:
        st.switch_page(target)


# ---------------------------------------------------------------------------
# Basket checkout
# ---------------------------------------------------------------------------
KEYS_CK = {"ck_basket": None, "ck_rivals": ["Core rivals", "All tracked chains"], "ck_area": None}


def page_checkout() -> None:
    page_header("Prices", "Basket checkout",
                "What a shopper really pays for the same basket on every channel — items, delivery and service "
                "fees — and what would bring Pizza Hut level.")
    menu, fees = _menu(), _fees()
    if _need_data(menu):
        return
    areas = sorted(menu[menu["Brand"] == PH]["area_name"].unique())
    _restore({"ck_rivals": KEYS_CK["ck_rivals"], "ck_area": areas,
              "ck_basket": [*dc.PRESET_BASKETS, "Custom basket"]})
    c = st.columns([1.3, 1, 1])
    with c[0]:
        name, basket = _basket_ui(menu, "ck")
    rivals = c[1].radio("Compare Pizza Hut with", KEYS_CK["ck_rivals"], key="ck_rivals",
                        help="Core rivals = Domino's, Papa John's, Freedom Pizza. All chains adds Dodo, 800 Pizza, "
                             "Maestro, Little Caesars and Papa Murphy's (several are take-and-bake or heavily discounted).")
    if not areas:
        st.info("Pizza Hut's menu has not been collected yet.")
        return
    area = c[2].selectbox("Delivery area", areas, key="ck_area")
    _publish(["ck_basket", "ck_rivals", "ck_area"])
    _views("ck", ["ck_basket", "ck_rivals", "ck_area"])
    if not basket:
        st.info("Choose at least one item.")
        return
    allc = rivals == "All tracked chains"
    quotes = dc.channel_quotes(dc.scope(menu, allc), dc.scope(fees, allc), basket)
    q = quotes[quotes["Area"] == area]
    full = q[q["Complete"]]
    field = dc.hut_vs_field(quotes, area)
    if field is None:
        st.warning("Pizza Hut and at least one rival must both list every item in this basket for this area.")
        if not q.empty:
            st.dataframe(q[["Channel", "Complete", "Missing", "Items"]], hide_index=True, width="stretch")
        return

    h, r = field["hut"], field["rival"]
    gap = field["gap"]
    _kpi([("Pizza Hut pays", aed(h["Payable"]), f"{h['Channel']} · rank {field['rank']} of {field['of']}"),
          ("Cheapest rival", aed(r["Payable"]), r["Channel"]),
          ("Gap to cheapest", ("+" if gap > 0 else "") + aed(gap), "Pizza Hut is dearer" if gap > 0 else "Pizza Hut leads",
           "bad" if gap > 0 else "good"),
          ("Gap to rival median", ("+" if h["Payable"] > field["median_rival"] else "") + aed(h["Payable"] - field["median_rival"]),
           f"median {aed(field['median_rival'])}", "bad" if h["Payable"] > field["median_rival"] else "good")])

    section("Which channel wins at checkout?", "What the shopper pays, split into items and fees. Pizza Hut's items are red.")
    with st.container(border=True):
        st.altair_chart(_chart_stack(full), width="stretch")

    c1, c2 = st.columns(2)
    with c1:
        section("What explains the gap?")
        parts = pd.DataFrame({"Component": ["Item prices", "Delivery + service fees", "Total gap"],
                              "Pizza Hut minus cheapest rival (AED)": [field["items_gap"], field["fees_gap"], gap]})
        st.dataframe(parts, hide_index=True, width="stretch",
                     column_config={"Pizza Hut minus cheapest rival (AED)": st.column_config.NumberColumn(format="%+.2f")})
        driver = "item prices" if abs(field["items_gap"]) >= abs(field["fees_gap"]) else "fees"
        st.caption(f"Most of the difference comes from {driver}." if gap > 0 else "Pizza Hut already leads on this basket.")
    with c2:
        section("What would close it?")
        opts = dc.ways_to_close(field)
        if opts:
            st.dataframe(pd.DataFrame(opts).assign(Possible=lambda d: d["Possible"].map({True: "Yes", False: "Not alone"})),
                         hide_index=True, width="stretch")
            st.caption("Each lever is sized on its own. The delivery fee closes the gap only if it is at least as large.")
        else:
            st.success("No gap to close: Pizza Hut is the lowest payable in this area.")

    section("Does the cheapest-looking basket still win at checkout?",
            "Rank by item prices alone vs rank after fees. A rank change means fees decide the winner.")
    rk = full.assign(**{"Rank on items": full["Items"].rank(method="min").astype(int),
                        "Rank at checkout": full["Payable"].rank(method="min").astype(int)}) \
        .sort_values("Rank at checkout")
    rk["Moves"] = (rk["Rank on items"] - rk["Rank at checkout"]).map(lambda d: "" if d == 0 else f"{d:+d}")
    rk["Meets min."] = rk["Meets minimum"].map({True: "Yes", False: "No"})
    cols = ["Channel", "Items", "Delivery", "Service", "Small-order", "Payable", "Rank on items", "Rank at checkout",
            "Moves", "Minimum order", "Meets min.", "ETA"]
    cols = [c for c in cols if c not in ("Service", "Small-order") or rk[c].gt(0).any()]  # hide all-zero fee columns
    st.dataframe(rk[cols], hide_index=True, width="stretch",
                 column_config={c: st.column_config.NumberColumn(c, format="AED %.2f")
                                for c in ("Items", "Delivery", "Service", "Small-order", "Payable", "Minimum order")} |
                                {"Rank on items": st.column_config.NumberColumn("Rank (items)", format="%d"),
                                 "Rank at checkout": st.column_config.NumberColumn("Rank (checkout)", format="%d")})
    flips = rk[rk["Rank on items"] != rk["Rank at checkout"]]
    if not flips.empty:
        st.caption(f"Fees change the order for {len(flips)} of {len(rk)} channels.")

    section("Which rival receipt should we check first?",
            "Open the cheapest rival's cart to confirm the price we recorded still holds.")
    first = full[full["Brand"] != PH].sort_values("Payable").head(3)
    st.dataframe(first[["Channel", "Items", "Delivery", "Payable", "ETA"]], hide_index=True, width="stretch",
                 column_config={c: st.column_config.NumberColumn(format="AED %.2f") for c in ("Items", "Delivery", "Payable")})

    section("Budget fit", "Which single item could be left out to bring Pizza Hut's checkout within a budget?")
    if len(basket) > 1 or sum(basket.values()) > 1:
        budget = st.number_input("Shopper budget (AED, all in)", 10.0, 1000.0, float(round(r["Payable"] + 1)), 5.0, key="ck_budget")
        hut_prices = menu[(menu["Brand"] == PH) & (menu["platform_code"] == h["platform_code"]) &
                          (menu["area_name"] == area)].groupby("compare_key")["price"].min()
        rows = []
        for k, qty in basket.items():
            if k not in hut_prices:
                continue
            sub = h["Items"] - hut_prices[k]
            t = dc.checkout_total(sub, {"delivery_fee": h["Delivery"], "service_fee": h["Service"]})
            rows.append({"Leave out": describe_key(k), "Items left": round(sub, 2), "Payable": round(t["Payable"], 2),
                         "Within budget": "Yes" if t["Payable"] <= budget else "No"})
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
        st.caption("Dropping a single unit of the item; fee rules as on the platform today.")
    else:
        st.caption("Add a second item to test what can be dropped.")

    gone = q[~q["Complete"]]
    if not gone.empty:
        with st.expander(f"{len(gone)} channels are left out because they don't list the whole basket"):
            st.dataframe(gone.assign(Missing=gone["Missing"].map(lambda m: ", ".join(describe_key(k) for k in m)))
                         [["Channel", "Missing"]], hide_index=True, width="stretch")
    _excel({"Checkout": q, "Gap": parts}, "basket_checkout.xlsx", "ck_xl")
    st.caption("Prices and fees are exactly as collected from each platform's latest run; item prices use the cheapest "
               "matching listing per channel. Brands not listed on a channel are not estimated.")


# ---------------------------------------------------------------------------
# Area map
# ---------------------------------------------------------------------------
LAYERS = {
    "Basket payable gap": ("Payable gap", "AED", "Hut payable minus cheapest rival, for the chosen basket on Talabat"),
    "Delivery fee gap": ("Fee gap", "AED", "Hut delivery fee minus rival median"),
    "Delivery time gap": ("ETA gap", "min", "Hut delivery time minus rival median"),
    "Rating gap": ("Rating gap", "stars", "Hut rating minus rival median (negative = worse)"),
    "Rivals ranked above Hut": ("Rivals ranked above Hut", "chains", "Tracked chains listed ahead of Hut in Talabat's pizza list"),
}


def page_map() -> None:
    page_header("Map", "Where Pizza Hut is exposed",
                "Every scanned UAE delivery area, compared on price, fees, speed, rating and visibility.")
    li = _listings()
    menu, fees = _menu(), _fees()
    if li.empty:
        _empty_state()
        return
    _stale_notice()
    _restore({"mp_layer": list(LAYERS), "mp_rivals": ["Core rivals", "All tracked chains"],
              "mp_basket": list(dc.PRESET_BASKETS)})
    c = st.columns([1.3, 1, 1])
    layer = c[0].selectbox("Map layer", list(LAYERS), key="mp_layer")
    rivals = c[1].radio("Compare with", ["Core rivals", "All tracked chains"], key="mp_rivals")
    basket_name = c[2].selectbox("Basket (for the payable layer)", list(dc.PRESET_BASKETS), index=1, key="mp_basket")
    _publish(["mp_layer", "mp_rivals", "mp_basket"])
    allc = rivals == "All tracked chains"
    li_s = dc.scope(li, allc)
    q = dc.channel_quotes(dc.scope(menu, allc), dc.scope(fees, allc), dc.PRESET_BASKETS[basket_name])
    items = {}
    if not q.empty:
        t = q[(q["platform_code"] == "talabat") & q["Complete"]]
        items = t.groupby("Brand")["Items"].mean().to_dict()
    ap = dc.area_position(li_s, items)
    if ap.empty:
        st.info("Pizza Hut was not found in any scanned area's pizza listing.")
        return
    col, unit, explain = LAYERS[layer]
    if col not in ap.columns:
        st.info("The basket layer needs Pizza Hut and a rival priced on Talabat for this basket.")
        return
    ap["Lat"] = ap["Area"].map(lambda a: dc.AREA_COORDS.get(a, (None, None))[0])
    ap["Lon"] = ap["Area"].map(lambda a: dc.AREA_COORDS.get(a, (None, None))[1])
    emirates = ["All"] + sorted(ap["Emirate"].unique())
    em = st.pills("Emirate", emirates, default="All", key="mp_em") or "All"
    view = ap if em == "All" else ap[ap["Emirate"] == em]
    bad = (view[col].fillna(0) <= -0.3) if col == "Rating gap" else (view[col].fillna(0) > 0.5)
    view = view.assign(Disadvantaged=bad)

    _kpi([("Areas scanned", str(len(view)), "with Pizza Hut listed"),
          (f"Areas where Hut trails", f"{int(bad.sum())} of {len(view)}", explain,
           "bad" if bad.mean() > .5 else ("good" if bad.mean() == 0 else "")),
          ("Worst area", str(view.sort_values(col, ascending=(col == 'Rating gap')).iloc[0]["Area"]) if view[col].notna().any() else "—",
           f"{view[col].dropna().max() if col != 'Rating gap' else view[col].dropna().min():+.1f} {unit}" if view[col].notna().any() else ""),
          ("Median rival delivery fee", fee_text(view["Rival median fee"].median()), f"Pizza Hut charges {fee_text(view['Hut fee'].median())}")])

    try:
        import pydeck as pdk
        plot = view.dropna(subset=["Lat", "Lon"]).copy()
        plot["color"] = plot["Disadvantaged"].map(lambda b: [200, 16, 46, 210] if b else [27, 175, 122, 210])
        plot["metric"] = plot[col].map(lambda v: "—" if pd.isna(v) else f"{v:+.1f} {unit}")
        plot["radius"] = 2600 + 700 * plot["Rivals listed"].fillna(0)
        deck = pdk.Deck(
            layers=[pdk.Layer("ScatterplotLayer", plot, get_position=["Lon", "Lat"], get_fill_color="color",
                              get_radius="radius", pickable=True, stroked=True, get_line_color=[255, 255, 255],
                              line_width_min_pixels=2)],
            initial_view_state=pdk.ViewState(latitude=plot["Lat"].mean(), longitude=plot["Lon"].mean(),
                                             zoom=7.2 if em == "All" else 9, pitch=0),
            tooltip={"html": "<b>{Area}</b><br/>" + layer + ": {metric}<br/>Hut rank {Hut rank} of {Listed}<br/>"
                              "Hut fee AED {Hut fee} · ETA {Hut ETA (min)} min", "style": {"fontSize": "12px"}},
            map_style="light")
        with st.container(border=True):
            st.pydeck_chart(deck, height=430)
        st.caption("Red = Pizza Hut trails the rival median on this layer; green = level or ahead. "
                   "Circle size = number of tracked rival chains listed in the area. Area centres are approximate.")
    except Exception:  # map is an enhancement; the table below carries the same information
        st.map(view.dropna(subset=["Lat", "Lon"]).rename(columns={"Lat": "lat", "Lon": "lon"}))

    section("Is the pressure widespread or concentrated?")
    ch = alt.Chart(view.dropna(subset=[col])).mark_bar().encode(
        y=alt.Y("Area:N", sort="-x", title=None, axis=alt.Axis(labelColor=INK, ticks=False)),
        x=alt.X(f"{col}:Q", title=f"{layer} ({unit})"),
        color=alt.condition(alt.datum.Disadvantaged, alt.value(RED), alt.value(GREEN)),
        tooltip=["Area", alt.Tooltip(f"{col}:Q", format=".1f")]).properties(height=max(220, 26 * len(view)))
    with st.container(border=True):
        st.altair_chart(ch, width="stretch")

    section("Where to act first", "Pressure types: fee (dearer delivery), speed (≥10 min slower), rating (≥0.3 lower), "
                                  "visibility (4+ chains ranked ahead), basket (dearer at checkout).")
    def _pair(a, b, fmt):
        return "—" if pd.isna(a) or pd.isna(b) else f"{fmt(a)} vs {fmt(b)}"
    tbl = view.assign(_n=view["Pressure"].str.count(",").add(1).where(view["Pressure"] != "none", 0)).sort_values("_n", ascending=False)
    out = pd.DataFrame({
        "Area": tbl["Area"], "Emirate": tbl["Emirate"],
        "Rank in list": [f"{int(r)} of {int(n)}" for r, n in zip(tbl["Hut rank"], tbl["Listed"])],
        "Rivals ahead": tbl["Rivals ranked above Hut"].astype(int),
        "Rating (Hut vs rivals)": [_pair(a, b, lambda v: f"{v:.1f}") for a, b in zip(tbl["Hut rating"], tbl["Rival median rating"])],
        "Delivery fee": [_pair(a, b, fee_text) for a, b in zip(tbl["Hut fee"], tbl["Rival median fee"])],
        "Delivery time": [_pair(a, b, lambda v: f"{v:.0f} min") for a, b in zip(tbl["Hut ETA (min)"], tbl["Rival median ETA"])],
    })
    if "Payable gap" in tbl.columns:
        out["Basket gap"] = tbl["Payable gap"].values
    out["Pressure"] = tbl["Pressure"].values
    st.dataframe(out, hide_index=True, width="stretch",
                 column_config={"Basket gap": st.column_config.NumberColumn(format="%+.2f AED")})

    section("Which checkout thresholds should Pizza Hut test?",
            "What it would cost per order to match the rival median delivery fee and minimum order.")
    fee_gap = view[view["Fee gap"] > 0]
    th = pd.DataFrame({
        "Threshold": ["Delivery fee", "Minimum order"],
        "Pizza Hut": [fee_text(view["Hut fee"].median()), min_text(view["Hut minimum"].median())],
        "Rival median": [fee_text(view["Rival median fee"].median()), min_text(view["Rival median minimum"].median())],
        "Areas where Hut is stricter": [int((view["Fee gap"] > 0).sum()), int((view["Minimum gap"] > 0).sum())],
        "Cost per order to match (AED)": [round(max(view["Hut fee"].median() - view["Rival median fee"].median(), 0), 2), 0.0]})
    st.dataframe(th, hide_index=True, width="stretch",
                 column_config={"Cost per order to match (AED)": st.column_config.NumberColumn(format="AED %.2f")})
    if not fee_gap.empty:
        st.caption(f"Matching the median delivery fee would cost about {aed(fee_gap['Fee gap'].mean())} per order in "
                   f"{len(fee_gap)} areas. A minimum-order change costs nothing per order but can lower average basket size.")
    st.caption("Basket payable uses item prices measured on Talabat in Dubai Marina and Downtown Dubai with each area's own delivery fee; "
               "other areas' menus are not collected separately.")
    _excel({"Areas": view.drop(columns=["Disadvantaged"])}, "area_position.xlsx", "mp_xl")


# ---------------------------------------------------------------------------
# Offer designer
# ---------------------------------------------------------------------------
def page_offers() -> None:
    page_header("Menu & offers", "Offer designer",
                "Size a credit, discount or free-delivery offer against what rivals charge at checkout, then see "
                "what it costs. Value for money across sizes and rival discount depth are alongside.")
    menu, fees = _menu(), _fees()
    if _need_data(menu):
        return
    tab = st.tabs(["Offer simulator", "Size & group value", "Rival discounts"])

    with tab[0]:
        _restore({"of_bench_l": ["Rival median", "Cheapest rival"], "of_kind_l": ["Flat AED off", "% off items", "Free delivery"],
                  "of_rivals": ["Core rivals", "All tracked chains"], "of_value": float, "of_min": float, "of_target": int})
        c = st.columns(3)
        allc = c[0].radio("Compare with", ["Core rivals", "All tracked chains"], key="of_rivals") == "All tracked chains"
        bench_label = c[1].radio("Match", ["Rival median", "Cheapest rival"], key="of_bench_l", horizontal=True)
        bench = "Rival median" if bench_label == "Rival median" else "Rival payable"
        names = c[2].multiselect("Baskets", list(dc.PRESET_BASKETS), default=list(dc.PRESET_BASKETS), key="of_baskets")
        grid = dc.scenario_grid(dc.scope(menu, allc), dc.scope(fees, allc), {n: dc.PRESET_BASKETS[n] for n in names})
        if grid.empty:
            st.info("No basket is listed by Pizza Hut and a rival in a measured area.")
        else:
            section("What credit reaches the target share of scenarios?",
                    "A scenario is one basket in one measured area. Credit = flat AED off the Pizza Hut checkout.")
            target = st.slider("Target share of scenarios at or below the rival benchmark", 10, 100, 75, 5, key="of_target") / 100
            need = dc.credit_for_share(grid, target, bench)
            curve = dc.credit_curve(grid, bench)
            _kpi([("Credit needed", aed(need), f"for {target * 100:.0f}% of {len(grid)} scenarios"),
                  ("Share covered today", f"{(grid['Hut payable'] <= grid[bench]).mean() * 100:.0f}%", "with no offer"),
                  ("Largest gap", aed((grid['Hut payable'] - grid[bench]).max()), "full parity credit")])
            line = alt.Chart(curve).mark_line(strokeWidth=3, color=RED, interpolate="step-after").encode(
                x=alt.X("Credit:Q", title="Flat credit (AED)"), y=alt.Y("Share:Q", title="Scenarios at or below benchmark",
                                                                      axis=alt.Axis(format="%"), scale=alt.Scale(domain=[0, 1])),
                tooltip=[alt.Tooltip("Credit:Q", format=".2f"), alt.Tooltip("Share:Q", format=".0%")])
            mark = alt.Chart(pd.DataFrame({"Credit": [need], "Share": [target]})).mark_point(size=160, filled=True, color=INK).encode(x="Credit:Q", y="Share:Q")
            with st.container(border=True):
                st.altair_chart(line + mark, width="stretch")

            section("Model offer terms")
            cc = st.columns(3)
            kind_lab = cc[0].selectbox("Offer type", ["Flat AED off", "% off items", "Free delivery"], key="of_kind_l")
            kind = {"Flat AED off": "flat", "% off items": "pct", "Free delivery": "free_delivery"}[kind_lab]
            value = cc[1].number_input("Value (AED or %)", 0.0, 500.0, float(round(need, 1)) if kind == "flat" else 10.0, 0.5,
                                       key="of_value", disabled=(kind == "free_delivery"))
            mins = cc[2].number_input("Minimum spend (AED)", 0.0, 500.0, 0.0, 5.0, key="of_min")
            _publish(["of_rivals", "of_bench_l", "of_kind_l", "of_value", "of_min", "of_target"])
            _views("of", ["of_rivals", "of_bench_l", "of_kind_l", "of_value", "of_min", "of_target"])
            res = dc.evaluate_offer(grid, dc.Offer(kind, value, mins), bench)
            win = int(res["At or below rivals"].sum())
            _kpi([("Scenarios won", f"{win} of {len(res)}", "at or below the benchmark after the offer"),
                  ("Average offer cost", aed(res["Offer cost"].mean()), "per redeemed order"),
                  ("Cost per scenario won", aed(res["Offer cost"].sum() / win) if win else "—", "total cost ÷ wins")])
            show = res[["Basket", "Area", "Hut payable", "Offer cost", "Payable after offer", bench, "Gap after offer", "At or below rivals"]]
            st.dataframe(show.assign(**{"At or below rivals": show["At or below rivals"].map({True: "Yes", False: "No"})}),
                         hide_index=True, width="stretch",
                         column_config={c: st.column_config.NumberColumn(format="AED %.2f") for c in
                                        ("Hut payable", "Offer cost", "Payable after offer", bench)} |
                                       {"Gap after offer": st.column_config.NumberColumn(format="%+.2f")})

            section("Blanket parity or local credits?", "One flat credit big enough for the worst scenario, versus credits sized to each scenario's gap.")
            bl = dc.blanket_vs_local(grid, bench)
            _kpi([("Blanket credit", aed(bl["blanket_credit"]), f"applied to all {bl['scenarios']} scenarios"),
                  ("Blanket cost", aed(bl["blanket_cost"]), "one order in each scenario"),
                  ("Local credits cost", aed(bl["local_cost"]), "only where Hut is dearer"),
                  ("Saving from local", f"{bl['saving_pct']:.0f}%", aed(bl["saving"]))])
            section("What price on the rival side changes the result?",
                    "The smallest offer that makes Hut competitive in each scenario.")
            st.dataframe(grid.assign(**{"Smallest competitive credit": (grid["Hut payable"] - grid[bench]).clip(lower=0).round(2)})
                         [["Basket", "Area", "Hut payable", bench, "Smallest competitive credit"]],
                         hide_index=True, width="stretch",
                         column_config={c: st.column_config.NumberColumn(format="AED %.2f") for c in
                                        ("Hut payable", bench, "Smallest competitive credit")})
            _excel({"Scenarios": res}, "offer_designer.xlsx", "of_xl")
            st.caption("Item prices and fees are collected; the offer is hypothetical and shows shopper-side effects only. "
                       "Use Pilot economics to test whether it pays back.")

    with tab[1]:
        section("Size up or add one?", "Cost of the next size and of buying several smaller pizzas, for any matched recipe.")
        recipes = sorted({k.split("|")[1] for k in menu["compare_key"].dropna() if k.startswith("pizza|")})
        recipe = st.selectbox("Recipe", recipes, index=recipes.index("pepperoni") if "pepperoni" in recipes else 0,
                              format_func=lambda r: r.replace("_", " ").title(), key="sz_recipe")
        stated = dc.stated_inches(menu)
        st.caption("Diameters below default to what platforms print on their menus (e.g. 'Medium 10\"'). "
                   "Edit them to match Pizza Hut's actual pizzas — Pizza Hut's own listings don't state inches.")
        dcols = st.columns(3)
        diam = {s: dcols[i].number_input(f"{s.title()} diameter (in)", 5.0, 24.0, float(stated.get(s, {"small": 8, "medium": 10, "large": 12}[s])), 0.5, key=f"sz_{s}")
                for i, s in enumerate(("small", "medium", "large"))}
        lad = dc.size_ladder(menu, recipe, diam)
        if lad.empty:
            st.info("No channel lists this recipe in the collected menus.")
        else:
            st.dataframe(lad.drop(columns=["Brand"]), hide_index=True, width="stretch",
                         column_config={c: st.column_config.NumberColumn(format="%.2f") for c in lad.columns if c not in ("Channel", "Brand")})
            hut = lad[lad["Brand"] == PH]
            riv = lad[lad["Brand"] != PH]
            if not hut.empty and not riv.empty and pd.notna(hut.iloc[0].get("Large")) and pd.notna(hut.iloc[0].get("Medium")):
                h0 = hut.iloc[0]
                st.markdown(f"**Pizza Hut:** large costs **{aed(h0['Medium→Large (AED)'])}** more than a medium. "
                            f"Two mediums cost {aed(2 * h0['Medium'])} against {aed(h0['Large'])} for a large "
                            f"({'the large is cheaper' if h0['Large'] < 2 * h0['Medium'] else 'two mediums are cheaper'}).")
            st.caption("Negative “Large vs 2 mediums” means one large costs less than two mediums. Whether the portions are "
                       "equivalent depends on the diameters above.")

    with tab[2]:
        section("Who has the deepest discount?", "From struck-through prices on each brand's listed items (collected from Talabat and brand sites).")
        dd = dc.discount_depth(menu)
        if dd.empty:
            st.info("No discounted items in the latest collection.")
        else:
            ch = alt.Chart(dd).mark_bar().encode(
                y=alt.Y("Brand:N", sort="-x", title=None, axis=alt.Axis(labelColor=INK, ticks=False)),
                x=alt.X("Median discount %:Q", title="Median discount on items that are on sale (%)"),
                color=alt.value("#A8A29E"),
                tooltip=list(dd.columns)).properties(height=max(200, 30 * len(dd)))
            hut_bar = alt.Chart(dd[dd["Brand"] == PH]).mark_bar(color=RED).encode(y=alt.Y("Brand:N", sort="-x"), x="Median discount %:Q")
            with st.container(border=True):
                st.altair_chart(ch + hut_bar, width="stretch")
            st.dataframe(dd, hide_index=True, width="stretch")
            st.caption("A brand with 100% of its menu on sale is running a blanket discount, so its 'sale price' is its everyday price.")
        promos = _promos()
        if not promos.empty:
            section("Smallest competitive bundle", "Fixed-price bundles currently advertised, lowest first.")
            b = promos[promos["price"].notna() & ~promos["title"].str.contains(r"\(was", na=False)]
            b = b.groupby(["Brand", "title"], as_index=False).agg(price=("price", "min"), platform=("Platform", "first"))
            st.dataframe(b.sort_values("price").head(25).rename(columns={"title": "Offer", "price": "Price (AED)", "platform": "Platform"}),
                         hide_index=True, width="stretch", column_config={"Price (AED)": st.column_config.NumberColumn(format="AED %.2f")})


# ---------------------------------------------------------------------------
# Offers & price moves
# ---------------------------------------------------------------------------
def page_moves() -> None:
    page_header("Moves", "Rival offers & price moves",
                "When rival offers run and overlap, which launch days are quiet, and how long price gaps last.")
    ps = _promo_status()
    hist = _history(90)
    if ps.empty and hist.empty:
        _empty_state()
        return
    _stale_notice()
    t1, t2, t3 = st.tabs(["Offer calendar", "How long gaps last", "Recent price moves"])

    with t1:
        if ps.empty:
            st.info("No offers collected yet.")
        else:
            span = (pd.to_datetime(ps["last_seen"], utc=True).max() - pd.to_datetime(ps["first_seen"], utc=True).min()).days + 1
            st.caption(f"Offer history covers {span} days of collection. Start dates are when the collector first saw an "
                       "offer, not when the brand announced it.")
            brands = sorted(ps["Brand"].unique())
            pick = st.multiselect("Brands", brands, default=brands, key="mv_brands")
            v = ps[ps["Brand"].isin(pick)].copy()
            v["first"] = pd.to_datetime(v["first_seen"], utc=True).dt.tz_convert("Asia/Dubai").dt.tz_localize(None).dt.normalize()
            v["last"] = pd.to_datetime(v["last_seen"], utc=True).dt.tz_convert("Asia/Dubai").dt.tz_localize(None).dt.normalize()
            days = pd.date_range(v["first"].min(), v["last"].max())
            heat = pd.DataFrame([{"Brand": b, "Day": d, "Offers live": int(((g["first"] <= d) & (g["last"] >= d)).sum())}
                                 for b, g in v.groupby("Brand") for d in days])
            section("Offers live, brand by day", "How many distinct offers each brand showed on each day. Darker = more offers; Pizza Hut first.")
            order_b = [PH] + sorted(b for b in heat["Brand"].unique() if b != PH) if PH in set(heat["Brand"]) else sorted(heat["Brand"].unique())
            base = alt.Chart(heat).encode(y=alt.Y("Brand:N", sort=order_b, title=None, axis=alt.Axis(labelColor=INK, ticks=False, domain=False)),
                                          x=alt.X("yearmonthdate(Day):O", title=None, axis=alt.Axis(labelAngle=0, format="%a %d")))
            rect = base.mark_rect(cornerRadius=4, stroke="#FBF7F1", strokeWidth=3).encode(
                color=alt.Color("Offers live:Q", scale=alt.Scale(range=["#F3ECE2", "#C8102E"]), legend=None),
                tooltip=["Brand", alt.Tooltip("Day:T", format="%a %d %b"), "Offers live"])
            text = base.mark_text(fontWeight=600, fontSize=13).encode(
                text="Offers live:Q", color=alt.condition(alt.datum["Offers live"] > heat["Offers live"].max() * 0.55, alt.value("white"), alt.value(INK)))
            with st.container(border=True):
                st.altair_chart((rect + text).properties(height=36 * len(order_b) + 20), width="stretch")
            new = v[v["status"] == "New"]
            if not new.empty:
                st.caption("New in the last 26 hours: " + "; ".join(f"{r.Brand} — {r.title[:60]}" for r in new.head(5).itertuples()))

            section("Which launch window faces the least rival pressure?",
                    "Number of rival offers live on each day we have observed; fewer means a quieter launch.")
            lp = dc.launch_pressure(ps[ps["Brand"].isin(pick) | (ps["Brand"] == PH)])
            if lp.empty:
                st.info("Needs at least one rival offer.")
            else:
                bw = lp.groupby("Weekday")["Rival offers live"].mean().reindex(
                    ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]).dropna().reset_index()
                st.altair_chart(alt.Chart(bw.assign(Quiet=bw["Rival offers live"] == bw["Rival offers live"].min())).mark_bar(cornerRadiusEnd=4).encode(
                    color=alt.condition(alt.datum.Quiet, alt.value(GREEN), alt.value("#CFC7BC")),
                    x=alt.X("Weekday:N", sort=None, title=None, axis=alt.Axis(labelAngle=0)), y=alt.Y("Rival offers live:Q", title="Average rival offers live"),
                    tooltip=["Weekday", alt.Tooltip("Rival offers live:Q", format=".0f")]).properties(height=240), width="stretch")
                quiet = bw.sort_values("Rival offers live").iloc[0]
                st.caption(f"Quietest observed day: {quiet['Weekday']} (about {quiet['Rival offers live']:.0f} rival offers live). "
                           f"Based on {lp['day'].nunique()} observed days, so treat it as directional until history builds up.")
            section("How long do offers last?")
            life = ps.groupby("Brand")["running_days"].agg(["count", "median", "max"]).rename(
                columns={"count": "Offers seen", "median": "Median days live", "max": "Longest (days)"}).reset_index()
            st.dataframe(life, hide_index=True, width="stretch")
            section("All offers")
            allo = ps[["Brand", "Platform", "title", "status", "running_days", "first_seen", "last_seen"]].copy()
            for c in ("first_seen", "last_seen"):
                allo[c] = pd.to_datetime(allo[c], utc=True).dt.tz_convert("Asia/Dubai").dt.strftime("%d %b, %H:%M")
            st.dataframe(allo.rename(columns={"title": "Offer", "status": "Status", "running_days": "Days live",
                                              "first_seen": "First seen", "last_seen": "Last seen"}),
                         hide_index=True, width="stretch", height=320)

    with t2:
        if hist.empty:
            st.info("No price history yet.")
        else:
            keys = sorted(k for k in hist["compare_key"].dropna().unique() if k.startswith("pizza|"))
            default = keys.index("pizza|pepperoni|medium") if "pizza|pepperoni|medium" in keys else 0
            k = st.selectbox("Item", keys, index=default, format_func=describe_key, key="mv_key")
            gs = dc.gap_streaks(hist, k)
            if gs.empty:
                st.info("Pizza Hut or a rival has no history for this item.")
            else:
                cur = gs.iloc[-1]
                _kpi([("Pizza Hut now", aed(cur["Pizza Hut"]), ""),
                      ("Cheapest rival now", aed(cur["Cheapest rival"]), str(cur["Cheapest rival brand"])),
                      ("Gap now", f"{cur['Gap']:+.2f}", f"Hut above for {int(cur['Streak'])} day(s) in a row" if cur["Hut above"] else "Hut at or below"),
                      ("Days Hut above rival", f"{int(gs['Hut above'].sum())} of {len(gs)}", "in the observed window")])
                long = gs.melt(id_vars="day", value_vars=["Pizza Hut", "Cheapest rival"], var_name="Series", value_name="AED")
                with st.container(border=True):
                    st.altair_chart(alt.Chart(long).mark_line(strokeWidth=3, interpolate="step-after").encode(
                        x=alt.X("day:T", title=None), y=alt.Y("AED:Q", scale=alt.Scale(zero=False), title="Lowest price (AED)"),
                        color=alt.Color("Series:N", scale=alt.Scale(domain=["Pizza Hut", "Cheapest rival"], range=[RED, "#78716C"]),
                                        legend=alt.Legend(orient="top", title=None)),
                        tooltip=["Series", "day:T", "AED"]).properties(height=300), width="stretch")
            section("Which local price gaps persist?", "Every matched pizza: how many days Pizza Hut has been above the cheapest rival.")
            rows = []
            for key in keys:
                g = dc.gap_streaks(hist, key)
                if not g.empty:
                    rows.append({"Item": describe_key(key), "Hut now": g.iloc[-1]["Pizza Hut"], "Cheapest rival": g.iloc[-1]["Cheapest rival"],
                                 "Rival": g.iloc[-1]["Cheapest rival brand"], "Gap now": g.iloc[-1]["Gap"],
                                 "Days above": int(g["Hut above"].sum()), "Days observed": len(g),
                                 "Current streak": int(g.iloc[-1]["Streak"]),
                                 "Pattern": "Persistent" if g["Hut above"].all() else ("Mixed" if g["Hut above"].any() else "Hut leads")})
            if rows:
                st.dataframe(pd.DataFrame(rows).sort_values("Gap now", ascending=False), hide_index=True, width="stretch",
                             column_config={"Hut now": st.column_config.NumberColumn(format="AED %.2f"),
                                            "Cheapest rival": st.column_config.NumberColumn(format="AED %.2f"),
                                            "Gap now": st.column_config.NumberColumn(format="%+.2f")})
                st.caption("History starts at the first collection, so 'Persistent' means 'above every day we have watched'.")

    with t3:
        days = st.selectbox("Period", [7, 14, 30], index=1, format_func=lambda d: f"Last {d} days", key="mv_days")
        ch = _changes(days)
        if ch.empty:
            st.info("No item price changes in this period.")
        else:
            ch = ch.assign(Change=(ch["current_price"] - ch["previous_price"]).round(2),
                           Pct=((ch["current_price"] / ch["previous_price"] - 1) * 100).round(1))
            _kpi([("Changes", str(len(ch)), f"across {ch['Brand'].nunique()} brands"),
                  ("Rises", str(int((ch["Change"] > 0).sum())), ""), ("Cuts", str(int((ch["Change"] < 0).sum())), "")])
            top = ch.reindex(ch["Pct"].abs().sort_values(ascending=False).index).head(40)
            st.dataframe(top[["Brand", "platform_code", "area_name", "item_name", "size_label", "previous_price",
                              "current_price", "Change", "Pct", "current_at"]], hide_index=True, width="stretch")


# ---------------------------------------------------------------------------
# Pilot economics
# ---------------------------------------------------------------------------
KEYS_FIN = ["fp_aov", "fp_cogs", "fp_comm", "fp_deliv", "fp_credit", "fp_partner", "fp_orders", "fp_uplift",
            "fp_up", "fp_redeem", "fp_weeks", "fp_hurdle", "fp_lag", "fp_reserve", "fp_red", "fp_tshare", "fp_tup"]


def _heatmap(sens: pd.DataFrame) -> alt.LayerChart:
    long = sens.melt(id_vars="Credit (AED)", var_name="Uplift", value_name="Net")
    long["Credit"] = long["Credit (AED)"].map(lambda c: f"AED {c:g}")
    credits = [f"AED {c:g}" for c in sens["Credit (AED)"]]
    ups = list(sens.columns[1:])
    m = max(abs(long["Net"]).max(), 1)
    base = alt.Chart(long).encode(x=alt.X("Uplift:N", sort=ups, title="Extra orders from the offer", axis=alt.Axis(labelAngle=0, orient="top")),
                                  y=alt.Y("Credit:N", sort=credits, title="Credit per order"))
    rect = base.mark_rect(cornerRadius=4, stroke="#FBF7F1", strokeWidth=3).encode(
        color=alt.Color("Net:Q", scale=alt.Scale(domain=[-m, 0, m], range=["#C8102E", "#F6F1E9", "#1baf7a"]), legend=None),
        tooltip=["Credit", "Uplift", alt.Tooltip("Net:Q", format=",.0f", title="Net pilot (AED)")])
    text = base.mark_text(fontWeight=600, fontSize=13, color=INK).encode(text=alt.Text("Net:Q", format=",.0f"))
    return (rect + text).properties(height=44 * len(credits) + 30)


def page_finance() -> None:
    page_header("Finance", "Pilot economics",
                "Does a price-matching offer pay back? Item prices come from the collected data; cost and uptake "
                "figures are your assumptions, clearly separated below.")
    menu, fees = _menu(), _fees()
    default_aov = 97.0
    hut_price = rival_price = None
    if not menu.empty:
        q = dc.channel_quotes(dc.scope(menu, False), dc.scope(fees, False), dc.PRESET_BASKETS["Dinner for two"])
        areas = q["Area"].unique() if not q.empty else []
        f = dc.hut_vs_field(q, areas[0]) if len(areas) else None
        if f:
            default_aov, hut_price, rival_price = float(f["hut"]["Items"]), float(f["hut"]["Payable"]), float(f["rival"]["Payable"])
    st.markdown(f"<div class='sec-sub'>Starting point from live data: Pizza Hut's “Dinner for two” items cost "
                f"<b>{aed(default_aov)}</b>"
                + (f" ({aed(hut_price)} at checkout) against {aed(rival_price)} for the cheapest core rival." if hut_price else ".")
                + "</div>", unsafe_allow_html=True)
    results = st.container()          # filled after the inputs are read, but shown first
    _restore({k: (int if k == "fp_tshare" else float) for k in KEYS_FIN})

    section("Your assumptions", "Not visible in public data. Set them from your contracts and sales history.")
    c1, c2, c3 = st.columns(3)
    with c1, st.container(border=True):
        st.markdown("**Unit economics**")
        aov = st.number_input("Basket items value (AED)", 10.0, 1000.0, float(round(default_aov)), 5.0, key="fp_aov")
        cogs = st.number_input("Food + packaging cost (% of items)", 0.0, 90.0, 30.0, 1.0, key="fp_cogs")
        comm = st.number_input("Aggregator commission (% of items)", 0.0, 50.0, 20.0, 1.0, key="fp_comm",
                               help="Set from your Talabat contract.")
        deliv = st.number_input("Delivery cost Hut bears (AED/order)", 0.0, 50.0, 6.0, 0.5, key="fp_deliv")
    with c2, st.container(border=True):
        st.markdown("**The offer**")
        credit = st.number_input("Credit per redeemed order (AED)", 0.0, 200.0, 5.0, 0.5, key="fp_credit")
        partner = st.number_input("Reimbursed by partner (%)", 0.0, 100.0, 0.0, 5.0, key="fp_partner")
        redeem = st.number_input("Orders that use the credit (%)", 1.0, 100.0, 100.0, 5.0, key="fp_redeem")
        uplift = st.number_input("Extra orders from the offer (%)", 0.0, 300.0, 10.0, 1.0, key="fp_uplift")
        upside = st.number_input("Upside case uplift (%)", 0.0, 500.0, 25.0, 1.0, key="fp_up")
    with c3, st.container(border=True):
        st.markdown("**The pilot**")
        orders = st.number_input("Baseline weekly orders in scope", 1.0, 100000.0, 500.0, 50.0, key="fp_orders")
        weeks = st.number_input("Pilot length (weeks)", 1.0, 52.0, 4.0, 1.0, key="fp_weeks")
        hurdle = st.number_input("Contribution hurdle (AED per credited order)", 0.0, 200.0, 10.0, 1.0, key="fp_hurdle")
        lag = st.number_input("Days until partner repays", 0.0, 180.0, 30.0, 5.0, key="fp_lag")
    p = dc.Pilot(aov=aov, cogs_pct=cogs, commission_pct=comm, delivery_cost=deliv, credit=credit, partner_pct=partner,
                 weekly_orders=orders, uplift_pct=uplift, upside_uplift_pct=upside, redeem_pct=redeem, weeks=weeks,
                 hurdle=hurdle, reimb_days=lag)
    _publish(KEYS_FIN)
    _views("fp", KEYS_FIN)
    r = dc.pilot_result(p)
    cm = r["contribution_per_order"]
    be = r["breakeven_uplift_pct"]
    prob = dc.upside_probability(p)
    up = dc.pilot_result(replace(p, uplift_pct=p.upside_uplift_pct))["net_pilot"]

    with results:
        if cm <= 0:
            st.error("With these costs every order loses money before any credit. Revisit commission, food cost or delivery cost.")
        _kpi([("Contribution per order", aed(cm), f"{aed(r['contribution_after_credit'])} after credit", "bad" if cm <= 0 else ""),
              ("Net pilot result", ("+" if r["net_pilot"] >= 0 else "") + aed(r["net_pilot"]), f"over {p.weeks:g} weeks",
               "good" if r["net_pilot"] >= 0 else "bad"),
              ("Break-even uplift", "never" if be == float("inf") else f"{be:.1f}%",
               "never pays back at this credit" if be == float("inf") else f"≈ {r['breakeven_orders_week']:.0f} extra orders/week",
               "bad" if be == float("inf") else ""),
              ("Affordable credit", aed(r["affordable_credit"]), f"keeps AED {p.hurdle:g}/order after the credit",
               "good" if p.credit <= r["affordable_credit"] else "bad")])
        a, b, c = st.columns(3)
        with a, st.container(border=True, height=170):
            st.markdown("**Credit headroom**")
            st.markdown(f"Contribution is **{aed(cm)}** per order. To keep **{aed(p.hurdle)}**, credit can be at most "
                        f"**{aed(r['affordable_credit'])}**. Now: **{aed(p.credit)}** "
                        f"({'within' if p.credit <= r['affordable_credit'] else 'above'} the limit).")
        with b, st.container(border=True, height=170):
            st.markdown("**Upside needed to break even**")
            if prob is None:
                st.markdown(f"Even the upside ({p.upside_uplift_pct:g}%) loses **{aed(-up)}**: no probability breaks even.")
            elif prob == 0:
                st.markdown("The base case already breaks even.")
            else:
                st.markdown(f"Base **{aed(r['net_pilot'])}**, upside **{aed(up)}**. The upside must occur in at least "
                            f"**{prob * 100:.0f}%** of cases.")
        with c, st.container(border=True, height=170):
            st.markdown("**Cash to bridge**")
            st.markdown(f"Partner repays {p.partner_pct:g}% after {p.reimb_days:g} days. Peak cash tied up: **{aed(r['cash_bridge'])}**."
                        if p.partner_pct else "No partner funding set, so there is nothing to bridge.")

    section("Net pilot result by credit and uplift (AED)", f"Green pays back, red loses money. Your current setting is the AED {p.credit:g} row and the {p.uplift_pct:g}% column.")
    credits = sorted({round(c, 1) for c in (p.credit * 0.5, p.credit * 0.75, p.credit, p.credit * 1.5, p.credit * 2) if c > 0}) or [1.0]
    ups = sorted({max(round(u, 1), 0.0) for u in (p.uplift_pct * 0.5, p.uplift_pct, p.uplift_pct * 2, p.upside_uplift_pct)})
    sens = dc.sensitivity(p, credits, ups)
    with st.container(border=True):
        st.altair_chart(_heatmap(sens), width="stretch")

    c = st.columns(2)
    with c[0]:
        section("Price rise needed")
        pr = dc.price_rise_to_protect(p, hut_price, rival_price)
        with st.container(border=True):
            if pr["shortfall"] <= 0:
                st.success("The credit leaves contribution above the hurdle; no price rise is needed.")
            else:
                st.markdown(f"Contribution is **{aed(pr['shortfall'])}** short of the hurdle. Restoring it needs a rise of "
                            f"**{aed(pr['rise'])}** per basket ({pr['rise_pct']:.1f}%).")
                if pr["headroom"] is not None:
                    st.caption(f"Headroom before the cheapest rival's checkout price: {aed(pr['headroom'])} — "
                               + ("the rise fits." if pr["fits"] else "the rise would put Hut above the rival listing."))
    with c[1]:
        section("Voucher reserve")
        with st.container(border=True):
            k1, k2 = st.columns(2)
            reserve = k1.number_input("Reserve (AED)", 0.0, 1_000_000.0, 5000.0, 500.0, key="fp_reserve")
            red = k2.number_input("Expected redemption (%)", 1.0, 100.0, 30.0, 5.0, key="fp_red")
            inv = dc.voucher_invitations(reserve, p, red)
            st.markdown(f"Covers about **{inv:,.0f}** invitations at {red:g}% redemption and {aed(dc.net_credit(p))} net credit each."
                        if inv != float("inf") else "Credit is zero, so there is no cost per invitation.")

    section("Hold price, blanket credit, or targeted?")
    t = st.columns(2)
    share = t[0].slider("Share of orders a targeted credit reaches (%)", 5, 100, 30, 5, key="fp_tshare") / 100
    tup = t[1].number_input("Uplift among targeted customers (%)", 0.0, 500.0, 20.0, 1.0, key="fp_tup")
    plans = dc.targeted_vs_blanket(p, share, tup)
    with st.container(border=True):
        st.altair_chart(alt.Chart(plans).mark_bar(size=26, cornerRadiusEnd=4).encode(
            y=alt.Y("Plan:N", sort=None, title=None, axis=alt.Axis(labelColor=INK, ticks=False, domain=False, labelLimit=260)),
            x=alt.X("Net pilot contribution (AED):Q", title="Net pilot contribution (AED)"),
            color=alt.condition(alt.datum["Net pilot contribution (AED)"] >= 0, alt.value(GREEN), alt.value(RED)),
            tooltip=["Plan", alt.Tooltip("Net pilot contribution (AED):Q", format=",.0f")]).properties(height=150), width="stretch")
    _excel({"Assumptions": pd.DataFrame([vars(p)]), "Results": pd.DataFrame([r]), "Sensitivity": sens}, "pilot_economics.xlsx", "fp_xl")
    st.caption("Contribution = items × (1 − food cost − commission) − delivery cost. Credits are paid on every redeeming order, "
               "including orders that would have happened anyway. No figure on this page is a forecast.")


# ---------------------------------------------------------------------------
# Decision desk
# ---------------------------------------------------------------------------
# (question, audience, page, what it answers)
QUESTIONS: list[tuple[str, str, str, list[tuple[str, str, str]]]] = [
    ("Customer checkout", "Prices", "Basket checkout", [
        ("Which channel is cheapest for this basket after fees?", "Both", "Basket checkout", "Ranks every brand × platform by what the shopper pays."),
        ("Does the cheapest-looking basket still win at checkout?", "Both", "Basket checkout", "Compares rank on items vs rank after fees."),
        ("What explains the gap to the cheapest rival?", "Both", "Basket checkout", "Splits the gap into items and fees; lists levers that close it."),
        ("Which single item could a shopper drop to meet a budget?", "Marketing", "Basket checkout", "Re-prices the Hut checkout without each item."),
        ("Which rival receipt should we check first?", "Marketing", "Basket checkout", "Rival carts to verify manually.")]),
    ("Local competitive pressure", "Map", "Area map", [
        ("Where is Pizza Hut dearer, slower or less visible than rivals?", "Both", "Area map", "17 UAE delivery areas on six layers."),
        ("Is price pressure widespread or concentrated?", "Both", "Area map", "Area-by-area bars and a where-to-act-first table."),
        ("Which checkout thresholds should Pizza Hut test?", "Both", "Area map", "Delivery fee and minimum order vs rival median.")]),
    ("Menu and promotions", "Menu", "Offer designer", [
        ("What credit reaches a target share of scenarios at the rival median?", "Both", "Offer designer", "Credit curve and what-if offer terms."),
        ("Blanket parity or local credits?", "FP&A", "Offer designer", "Cost of one flat credit vs credits sized to each gap."),
        ("When does sizing up or adding a pizza cut the price?", "Marketing", "Offer designer", "Size ladder, large vs 2 mediums, AED per sq inch."),
        ("Who has the deepest discount and the smallest competitive bundle?", "Marketing", "Offer designer", "Discount depth by brand and cheapest advertised bundles.")]),
    ("Rival moves", "Moves", "Offers & price moves", [
        ("When do rival offers overlap and which launch window is quietest?", "Marketing", "Offers & price moves", "Offer calendar and live-offers-by-weekday."),
        ("How long did the same price gap persist?", "Both", "Offers & price moves", "Daily gap streaks for every matched pizza."),
        ("Which prices moved most recently?", "Both", "Offers & price moves", "Biggest item price changes.")]),
    ("Pilot economics", "Finance", "Pilot economics", [
        ("How much credit can Hut afford at the contribution hurdle?", "FP&A", "Pilot economics", "Unit contribution and affordable credit."),
        ("How many extra orders does the offer need to break even?", "FP&A", "Pilot economics", "Break-even uplift and orders per week."),
        ("How much cash must Hut bridge before reimbursement?", "FP&A", "Pilot economics", "Peak cash tied up by partner-funded credit."),
        ("How often must the upside case occur to break even?", "FP&A", "Pilot economics", "Probability weighting of base and upside cases."),
        ("Which price rise protects contribution?", "FP&A", "Pilot economics", "Rise needed vs headroom to the rival price."),
        ("Hold price, blanket credit or targeted credit?", "FP&A", "Pilot economics", "Three plans side by side.")]),
]


WS_DESC = {
    "Customer checkout": "What shoppers actually pay, fees included.",
    "Local competitive pressure": "Where Pizza Hut is exposed across the UAE.",
    "Menu and promotions": "Size an offer and see what rivals discount.",
    "Rival moves": "Offer timing and how long gaps last.",
    "Pilot economics": "Does the offer pay back?",
}


def page_desk() -> None:
    page_header("Decision desk", "What do you need to decide?",
                "Pick a question. Each opens the tool that answers it with live Pizza Hut and rival data.")
    menu, fees = _menu(), _fees()
    if not menu.empty:
        _stale_notice()
        grid = dc.scenario_grid(dc.scope(menu, False), dc.scope(fees, False), dc.PRESET_BASKETS)
        li = _listings()
        ap = dc.area_position(dc.scope(li, False)) if not li.empty else pd.DataFrame()
        cells = []
        if not grid.empty:
            lose = int((grid["Gap to median"] > 0).sum())
            cells.append(("Baskets where Hut is dearer", f"{lose} of {len(grid)}", "vs core-rival median, 4 baskets × 2 areas",
                          "bad" if lose > len(grid) / 2 else ""))
            worst = grid.sort_values("Gap to median", ascending=False).iloc[0]
            cells.append(("Largest gap to median", f"+{aed(worst['Gap to median'])}", f"{worst['Basket']} · {worst['Area']}", "bad"))
        if not ap.empty:
            cells.append(("Areas with a dearer delivery fee", f"{int((ap['Fee gap'] > 0).sum())} of {len(ap)}", "vs core-rival median"))
            cells.append(("Areas 10+ min slower", f"{int((ap['ETA gap'] >= 10).sum())} of {len(ap)}", "Talabat delivery estimate"))
        if cells:
            _kpi(cells)
    st.write("")
    c = st.columns([2, 1])
    text = c[0].text_input("Search questions", key="dk_search", placeholder="e.g. delivery fee, break-even, size")
    who = c[1].radio("For", ["Everyone", "Marketing", "FP&A"], horizontal=True, key="dk_who")
    shown = []
    for group, eyebrow, pg, rows in QUESTIONS:
        hits = [r for r in rows if (not text or text.lower() in (r[0] + r[3] + group).lower())
                and (who == "Everyone" or r[1] in (who, "Both"))]
        if hits:
            shown.append((group, eyebrow, pg, hits))
    if not shown:
        st.info("No question matches. Try a broader word such as “price”, “offer” or “fee”.")
    left, right = st.columns(2)
    for idx, (group, eyebrow, pg, hits) in enumerate(shown):
        with (left if idx % 2 == 0 else right), st.container(border=True):
            st.markdown(f'<div class="ws-head"><span class="t">{esc(group)}</span><span class="k">{esc(eyebrow)}</span></div>'
                        f'<p class="ws-sub">{esc(WS_DESC.get(group, ""))}</p>', unsafe_allow_html=True)
            for i, (qs, aud, page, note) in enumerate(hits):
                if st.button(qs, key=f"dk_{group}_{i}", type="tertiary", icon=":material/arrow_forward:",
                             help=f"{note} (for {aud})", width="stretch"):
                    _go(page)
    st.caption("Last collection " + (_fmt_age(menu["run_at"].max()) if not menu.empty and "run_at" in menu else "—"))
