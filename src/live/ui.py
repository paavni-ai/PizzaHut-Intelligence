"""Streamlit pages over automatically collected live market data."""
from __future__ import annotations

import io
from datetime import datetime, timezone
from typing import Any

import altair as alt
import pandas as pd
import streamlit as st

from src.live import store
from src.live.matching import describe_key

BRAND_ORDER = list(store.BRANDS)
BRAND_COLORS = {"Pizza Hut": "#C8102E", "Domino's": "#006491", "Papa John's": "#2D5F3F", "Freedom Pizza": "#E8A317"}
FRESH_HOURS = 30   # a source older than this is flagged stale (daily schedule + slack)


# ---------------------------------------------------------------------------
# Data access (cached briefly so page switches are fast; the job writes daily)
# ---------------------------------------------------------------------------
@st.cache_data(ttl=300, show_spinner=False)
def _menu() -> pd.DataFrame:
    df = pd.DataFrame(store.get_latest_menu())
    if not df.empty:
        df["Brand"] = df["brand_code"].map(store.BRANDS).fillna(df["brand_code"])
        df["Platform"] = df["platform_code"].map(store.PLATFORMS).fillna(df["platform_code"])
    return df


@st.cache_data(ttl=300, show_spinner=False)
def _fees() -> pd.DataFrame:
    df = pd.DataFrame(store.get_latest_fees())
    if not df.empty:
        df["Brand"] = df["brand_code"].map(store.BRANDS)
        df["Platform"] = df["platform_code"].map(store.PLATFORMS)
    return df


@st.cache_data(ttl=300, show_spinner=False)
def _promos() -> pd.DataFrame:
    df = pd.DataFrame(store.get_latest_promotions())
    if not df.empty:
        df["Brand"] = df["brand_code"].map(store.BRANDS)
        df["Platform"] = df["platform_code"].map(store.PLATFORMS)
    return df


@st.cache_data(ttl=300, show_spinner=False)
def _sources() -> pd.DataFrame:
    df = pd.DataFrame(store.get_sources_status())
    if not df.empty:
        df["Brand"] = df["brand_code"].map(store.BRANDS)
        df["Platform"] = df["platform_code"].map(store.PLATFORMS)
    return df


def _age_hours(ts: Any) -> float | None:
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
    hours = _age_hours(ts)
    if hours is None:
        return "never"
    if hours < 1:
        return f"{int(hours * 60)} min ago"
    if hours < 48:
        return f"{hours:.0f} h ago"
    return f"{hours / 24:.0f} days ago"


def header(title: str, subtitle: str) -> None:
    st.markdown(f"## {title}")
    st.caption(subtitle)


def _no_data_yet() -> None:
    src = _sources()
    if src.empty:
        st.warning(
            "The live collector has not completed a run against this database yet. "
            "It runs daily from GitHub Actions (`python -m src.live.run`). "
            "See **Data Sources & Refresh Log** for status."
        )
    else:
        st.warning("No successful collection is stored for this selection. "
                   "See **Data Sources & Refresh Log** for the exact error per platform.")


def _excel_download(frames: dict[str, pd.DataFrame], filename: str) -> None:
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        for sheet, frame in frames.items():
            frame.to_excel(writer, sheet_name=sheet[:31], index=False)
    st.download_button("⬇️ Download Excel", buffer.getvalue(), file_name=filename,
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


def _freshness_banner() -> None:
    src = _sources()
    if src.empty:
        return
    newest = src["last_success_at"].dropna().max() if src["last_success_at"].notna().any() else None
    worked = src[src["last_success_at"].notna()]
    stale = worked[worked["last_success_at"].map(lambda t: (_age_hours(t) or 1e9) > FRESH_HOURS)]
    never = src[src["last_success_at"].isna()]
    cols = st.columns(4)
    cols[0].metric("Last successful refresh", _fmt_age(newest))
    cols[1].metric("Sources with live data", f"{len(worked) - len(stale)} / {len(src)}")
    cols[2].metric("Menu rows tracked", f"{int(worked['last_items'].fillna(0).sum()):,}")
    cols[3].metric("Live promotions", f"{int(worked['last_promos'].fillna(0).sum()):,}")
    if not stale.empty:
        names = ", ".join(f"{r.Brand} on {r.Platform} ({r.area_name}, last success {_fmt_age(r.last_success_at)})"
                          for r in stale.itertuples())
        st.warning(f"Stale — not refreshed in the last {FRESH_HOURS} h: {names}. See Data Sources & Refresh Log.")
    if not never.empty:
        blocked = sorted({f"{r.Brand} website" if r.platform_code == "direct" else r.Platform
                          for r in never.itertuples() if r.last_status == "blocked"})
        st.caption("No data obtainable so far from: " + (", ".join(blocked) + " (bot protection / geo-block)" if blocked
                   else "") + (f"; {len(never)} source(s) in total — details in Data Sources & Refresh Log."))


# ---------------------------------------------------------------------------
# Comparison helpers
# ---------------------------------------------------------------------------
def _comparison_table(menu: pd.DataFrame, platform_codes: list[str]) -> pd.DataFrame:
    df = menu[menu["compare_key"].notna() & menu["price"].notna() & menu["platform_code"].isin(platform_codes)]
    if df.empty:
        return df
    # One price per brand per item: the lowest price across areas/platforms in the selection.
    pivot = df.pivot_table(index="compare_key", columns="Brand", values="price", aggfunc="min")
    pivot = pivot[[b for b in store.BRANDS.values() if b in pivot.columns]]
    pivot = pivot[pivot.notna().sum(axis=1) >= 2]
    pivot.insert(0, "Item", [describe_key(k) for k in pivot.index])
    if "Pizza Hut" in pivot.columns:
        others = [c for c in pivot.columns if c not in ("Item", "Pizza Hut")]
        comp_min = pivot[others].min(axis=1)
        pivot["Cheapest competitor"] = pivot[others].idxmin(axis=1, skipna=True)
        pivot["Pizza Hut vs cheapest (AED)"] = (pivot["Pizza Hut"] - comp_min).round(2)
        pivot["Pizza Hut vs cheapest (%)"] = ((pivot["Pizza Hut"] / comp_min - 1) * 100).round(1)
    return pivot.reset_index(drop=True)


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------
def page_overview() -> None:
    header("Market Overview", "Live prices, promotions and delivery charges collected automatically from each "
           "brand's own ordering site and the delivery apps. Every figure links back to its source run.")
    _freshness_banner()
    menu = _menu()
    if menu.empty:
        _no_data_yet()
        return

    money_cols = {b: st.column_config.NumberColumn(b, format="AED %.2f") for b in store.BRANDS.values()}
    for title, platforms, note in (
        ("Pizza Hut vs competitors on Talabat", ["talabat"],
         "Same platform and same delivery areas for every brand — the like-for-like view."),
        ("Brand websites / apps", ["direct"],
         "Each brand's own ordering site. Pizza Hut's official site blocks non-UAE access, so it is absent here."),
    ):
        st.markdown(f"#### {title}")
        st.caption(note + " Each price is the lowest a customer pays today for that recipe and size — cheapest crust, including any discount the platform shows.")
        table = _comparison_table(menu, platforms)
        if table.empty:
            st.info("No pizza is matched across two or more brands for this platform in the latest runs.")
            continue
        if "Pizza Hut vs cheapest (%)" in table.columns:
            gap = table.dropna(subset=["Pizza Hut vs cheapest (%)"])
            if not gap.empty:
                c = st.columns(3)
                c[0].metric("Matched items", len(gap))
                c[1].metric("Pizza Hut cheapest on", f"{int((gap['Pizza Hut vs cheapest (AED)'] <= 0).sum())} items")
                c[2].metric("Median gap vs cheapest rival", f"{gap['Pizza Hut vs cheapest (%)'].median():+.1f}%")
        st.dataframe(table, hide_index=True, width="stretch", column_config=money_cols)

    changes = pd.DataFrame(store.get_price_changes())
    st.markdown("#### Price changes since the previous run")
    if changes.empty:
        st.caption("No item changed price between each source's two most recent successful runs.")
    else:
        changes["Brand"] = changes["brand_code"].map(store.BRANDS)
        changes["Platform"] = changes["platform_code"].map(store.PLATFORMS)
        changes["Change (AED)"] = (changes["current_price"] - changes["previous_price"]).round(2)
        st.dataframe(changes[["Brand", "Platform", "area_name", "item_name", "size_label", "previous_price",
                              "current_price", "Change (AED)", "current_at"]],
                     hide_index=True, width="stretch")

    promos = _promos()
    st.markdown("#### Live promotions right now")
    if promos.empty:
        st.caption("No promotions were shown on any source in its latest run.")
    else:
        st.dataframe(promos.groupby(["Brand", "Platform"]).size().rename("Live offers").reset_index(),
                     hide_index=True)


def page_menus() -> None:
    header("Menus & Prices", "The full menu exactly as each platform shows it in its latest successful run.")
    menu = _menu()
    if menu.empty:
        _no_data_yet()
        return
    c = st.columns(4)
    brands = [b for b in store.BRANDS.values() if b in set(menu["Brand"])]
    brand = c[0].selectbox("Brand", brands)
    sub = menu[menu["Brand"] == brand]
    platform = c[1].selectbox("Platform", sorted(sub["Platform"].unique()))
    sub = sub[sub["Platform"] == platform]
    area = c[2].selectbox("Delivery area", sorted(sub["area_name"].unique()))
    sub = sub[sub["area_name"] == area]
    cats = ["All"] + sorted(sub["category"].fillna("Uncategorised").unique())
    cat = c[3].selectbox("Category", cats)
    if cat != "All":
        sub = sub[sub["category"].fillna("Uncategorised") == cat]
    first = sub.iloc[0]
    st.caption(f"Branch: **{first['branch_name'] or 'not stated by platform'}** · collected "
               f"{_fmt_age(first['run_at'])} ({first['run_at']}) · source: {first['run_source_url']}")
    query = st.text_input("Search items")
    if query:
        sub = sub[sub["item_name"].str.contains(query, case=False, na=False)]
    view = sub[["category", "item_name", "size_label", "crust", "price", "original_price", "is_available",
                "kind", "description"]].rename(columns={
        "category": "Category", "item_name": "Item", "size_label": "Size", "crust": "Crust",
        "price": "Price (AED)", "original_price": "Was (AED)", "is_available": "Available",
        "kind": "Type", "description": "Description"})
    view["Available"] = view["Available"].map({1: "Yes", 0: "No"})
    st.dataframe(view, hide_index=True, width="stretch", height=560,
                 column_config={"Price (AED)": st.column_config.NumberColumn(format="%.2f"),
                                "Was (AED)": st.column_config.NumberColumn(format="%.2f")})
    st.caption(f"{len(view)} rows")
    _excel_download({"Menu": view}, f"{brand}_{platform}_{area}_menu.xlsx".replace(" ", "_").replace("'", ""))

    # Platform markup: the same item on delivery apps vs the brand website.
    all_brand = menu[menu["Brand"] == brand]
    if all_brand["platform_code"].nunique() > 1 and "direct" in set(all_brand["platform_code"]):
        st.markdown(f"#### {brand}: delivery-app prices vs brand website")
        key_cols = ["item_name_norm", "size_norm"]
        tmp = all_brand.assign(item_name_norm=all_brand["item_name"].str.casefold().str.strip(),
                               size_norm=all_brand["size_label"].fillna("").str.casefold().str.strip())
        base = tmp[tmp["platform_code"] == "direct"].groupby(key_cols)["price"].min().rename("Website")
        apps = tmp[tmp["platform_code"] != "direct"].pivot_table(index=key_cols, columns="Platform",
                                                                 values="price", aggfunc="min")
        joined = apps.join(base, how="inner").dropna(subset=["Website"])
        if joined.empty:
            st.caption("No identically named item/size found on both the website and a delivery app.")
        else:
            for col in apps.columns:
                joined[f"{col} markup %"] = ((joined[col] / joined["Website"] - 1) * 100).round(1)
            st.dataframe(joined.reset_index().rename(columns={"item_name_norm": "Item", "size_norm": "Size"}),
                         hide_index=True, width="stretch")


def page_compare() -> None:
    header("Competitor Comparison", "Same pizza recipe and size across brands, from each brand's latest run. "
           "Items are matched automatically by recipe and size; anything not confidently matched is left out "
           "rather than guessed.")
    menu = _menu()
    if menu.empty:
        _no_data_yet()
        return
    platforms = {store.PLATFORMS[p]: p for p in menu["platform_code"].unique()}
    chosen = st.multiselect("Compare prices on", list(platforms), default=[k for k, v in platforms.items() if v == "direct"] or list(platforms)[:1])
    table = _comparison_table(menu, [platforms[p] for p in chosen])
    if table.empty:
        st.info("No item is matched across at least two brands for this platform selection.")
        return
    kinds = st.radio("Show", ["Pizzas", "Sides & desserts", "All"], horizontal=True)
    if kinds == "Pizzas":
        table = table[table["Item"].str.contains("pizza")]
    elif kinds == "Sides & desserts":
        table = table[~table["Item"].str.contains("pizza")]
    money = {b: st.column_config.NumberColumn(b, format="AED %.2f") for b in store.BRANDS.values()}
    st.dataframe(table, hide_index=True, width="stretch", column_config=money)
    long = table.melt(id_vars=["Item"], value_vars=[b for b in store.BRANDS.values() if b in table.columns],
                      var_name="Brand", value_name="AED").dropna()
    if not long.empty:
        chart = alt.Chart(long).mark_bar().encode(
            y=alt.Y("Item:N", sort=None, title=None),
            x=alt.X("AED:Q", title="Price (AED)"),
            color=alt.Color("Brand:N", scale=alt.Scale(domain=list(BRAND_COLORS), range=list(BRAND_COLORS.values()))),
            yOffset="Brand:N",
            tooltip=["Item", "Brand", alt.Tooltip("AED:Q", format=".2f")],
        ).properties(height=max(300, 28 * len(table) * 2))
        st.altair_chart(chart, width="stretch")
    detail = menu[menu["compare_key"].isin(set(menu["compare_key"].dropna()))][
        ["Brand", "Platform", "area_name", "item_name", "size_label", "price", "compare_key", "run_at"]]
    with st.expander("Which exact item each brand price comes from"):
        st.dataframe(detail.sort_values(["compare_key", "Brand"]), hide_index=True, width="stretch")
    _excel_download({"Comparison": table, "Matched items": detail}, "competitor_comparison.xlsx")


def page_promotions() -> None:
    header("Promotions", "Offers shown on each platform in its latest run. An offer disappears from this page "
           "as soon as the platform stops showing it.")
    promos = _promos()
    if promos.empty:
        _no_data_yet()
        return
    c = st.columns(2)
    brand = c[0].multiselect("Brand", [b for b in store.BRANDS.values() if b in set(promos["Brand"])])
    platform = c[1].multiselect("Platform", sorted(promos["Platform"].unique()))
    view = promos
    if brand:
        view = view[view["Brand"].isin(brand)]
    if platform:
        view = view[view["Platform"].isin(platform)]
    for (b, p), group in view.groupby(["Brand", "Platform"], sort=False):
        areas = ", ".join(sorted(group["area_name"].unique()))
        st.markdown(f"#### {b} — {p}  ·  {len(group.drop_duplicates('title'))} offers  ·  {areas}")
        dedup = group.drop_duplicates(subset=["title", "description", "promo_code", "price"])
        out = dedup[["title", "description", "price", "discount_pct", "promo_code", "minimum_order",
                     "valid_until", "observed_at"]].rename(columns={
            "title": "Offer", "description": "Details", "price": "Deal price (AED)", "discount_pct": "Discount %",
            "promo_code": "Code", "minimum_order": "Min order (AED)", "valid_until": "Valid until",
            "observed_at": "Seen at"})
        st.dataframe(out.dropna(axis=1, how="all"), hide_index=True, width="stretch")
    _excel_download({"Promotions": view.drop(columns=["brand_code", "platform_code"], errors="ignore")},
                    "live_promotions.xlsx")


def page_fees() -> None:
    header("Delivery & Fees", "Delivery fee, service fee and minimum order as each platform shows them for the "
           "same delivery areas. A blank means the platform did not show that charge — it is not assumed to be zero.")
    fees = _fees()
    if fees.empty:
        _no_data_yet()
        return
    view = fees[["Brand", "Platform", "area_name", "branch_name", "delivery_fee", "service_fee", "service_fee_pct",
                 "service_fee_cap", "small_order_fee", "small_order_threshold", "minimum_order", "delivery_eta",
                 "notes", "observed_at"]].rename(columns={
        "area_name": "Area", "branch_name": "Branch", "delivery_fee": "Delivery fee", "service_fee": "Service fee",
        "service_fee_pct": "Service fee %", "service_fee_cap": "Service fee cap",
        "small_order_fee": "Small-order fee", "small_order_threshold": "Small order below",
        "minimum_order": "Minimum order", "delivery_eta": "ETA", "notes": "Notes", "observed_at": "Seen at"})
    st.dataframe(view.dropna(axis=1, how="all"), hide_index=True, width="stretch")

    st.markdown("#### Delivered cost of the same order")
    menu = _menu()
    keys = sorted(menu["compare_key"].dropna().unique()) if not menu.empty else []
    if not keys:
        return
    default = next((k for k in keys if k == "pizza|pepperoni|large"), keys[0])
    key = st.selectbox("Item", keys, index=keys.index(default), format_func=describe_key)
    qty = st.number_input("Quantity", 1, 10, 2)
    items = menu[menu["compare_key"] == key].groupby(["brand_code", "platform_code", "area_name"])["price"].min()
    rows = []
    for f in fees.itertuples():
        price = items.get((f.brand_code, f.platform_code, f.area_name))
        if price is None or pd.isna(price):
            continue
        subtotal = price * qty
        service = f.service_fee if pd.notna(f.service_fee) else (
            min(subtotal * f.service_fee_pct / 100, f.service_fee_cap if pd.notna(f.service_fee_cap) else 1e9)
            if pd.notna(f.service_fee_pct) else None)
        small = f.small_order_fee if (pd.notna(f.small_order_fee) and pd.notna(f.small_order_threshold)
                                      and subtotal < f.small_order_threshold) else 0.0
        known = [v for v in (f.delivery_fee, service) if v is not None and pd.notna(v)]
        rows.append({"Brand": f.Brand, "Platform": f.Platform, "Area": f.area_name, "Items (AED)": subtotal,
                     "Delivery": f.delivery_fee, "Service": service, "Small-order": small,
                     "Total (AED)": round(subtotal + sum(known) + small, 2),
                     "Below minimum order": bool(pd.notna(f.minimum_order) and subtotal < f.minimum_order),
                     "Fees missing": "delivery" if pd.isna(f.delivery_fee) else ""})
    if rows:
        out = pd.DataFrame(rows).sort_values("Total (AED)")
        st.dataframe(out, hide_index=True, width="stretch")
        st.caption("Before any promotion or promo code. Fees the platform did not show are listed under 'Fees missing' "
                   "and are not included in the total.")
    else:
        st.caption("No source has both this item and fee data in its latest run.")


def page_history() -> None:
    header("Price History", "Every collected price over time. One point per collection run.")
    menu = _menu()
    keys = sorted(menu["compare_key"].dropna().unique()) if not menu.empty else []
    if not keys:
        _no_data_yet()
        return
    c = st.columns([3, 1])
    key = c[0].selectbox("Item", keys, format_func=describe_key)
    days = c[1].selectbox("Period", [30, 90, 365], index=1, format_func=lambda d: f"Last {d} days")
    hist = pd.DataFrame(store.get_price_history(compare_key=key, days=days))
    if hist.empty:
        st.info("No history for this item yet.")
        return
    hist["Brand"] = hist["brand_code"].map(store.BRANDS)
    hist["Series"] = hist["Brand"] + " · " + hist["platform_code"].map(store.PLATFORMS) + " · " + hist["area_name"]
    hist["observed_at"] = pd.to_datetime(hist["observed_at"], utc=True)
    chart = alt.Chart(hist).mark_line(point=True, interpolate="step-after").encode(
        x=alt.X("observed_at:T", title=None), y=alt.Y("price:Q", title="AED", scale=alt.Scale(zero=False)),
        color=alt.Color("Series:N", legend=alt.Legend(orient="bottom", columns=2)),
        tooltip=["Series", "item_name", "size_label", alt.Tooltip("price:Q", format=".2f"), "observed_at:T"])
    st.altair_chart(chart.properties(height=420), width="stretch")
    if hist["observed_at"].dt.date.nunique() < 2:
        st.caption("Only one collection day so far — the trend line builds up with each daily run.")


def page_sources() -> None:
    header("Data Sources & Refresh Log", "Every automated collection attempt, including failures and platforms "
           "that blocked automated access. Raw responses are kept for 45 days for audit.")
    src = _sources()
    if src.empty:
        _no_data_yet()
    else:
        view = src[["Brand", "Platform", "area_name", "branch_name", "last_status", "last_attempt_at",
                    "last_success_at", "last_items", "last_promos", "last_http_status", "last_error",
                    "source_url"]].copy()
        view["Freshness"] = view["last_success_at"].map(_fmt_age)
        st.dataframe(view.rename(columns={"area_name": "Area", "branch_name": "Branch", "last_status": "Last result",
                                          "last_attempt_at": "Last attempt", "last_success_at": "Last success",
                                          "last_items": "Items", "last_promos": "Promos",
                                          "last_http_status": "HTTP", "last_error": "Error", "source_url": "URL"}),
                     hide_index=True, width="stretch")
    log = pd.DataFrame(store.get_run_log(300))
    st.markdown("#### Run log")
    if log.empty:
        st.caption("No runs yet.")
        return
    log["Brand"] = log["brand_code"].map(store.BRANDS)
    log["Platform"] = log["platform_code"].map(store.PLATFORMS)
    st.dataframe(log[["id", "started_at", "Brand", "Platform", "area_name", "status", "items_count",
                      "promos_count", "http_status", "error", "raw_sha256"]],
                 hide_index=True, width="stretch", height=380)
    run_id = st.number_input("Download the raw source response for run id", min_value=0, step=1, value=0)
    if run_id:
        raw = store.get_raw_snapshot(int(run_id))
        if raw is None:
            st.caption("No raw snapshot retained for that run (older than 45 days, or the run failed before a response).")
        else:
            st.download_button(f"⬇️ Raw response for run {run_id} ({len(raw):,} bytes)", raw,
                               file_name=f"live_run_{run_id}.txt")


PAGES = {
    "📊 Market Overview": page_overview,
    "🍕 Menus & Prices": page_menus,
    "⚖️ Competitor Comparison": page_compare,
    "🎁 Promotions": page_promotions,
    "🛵 Delivery & Fees": page_fees,
    "📈 Price History": page_history,
    "🗂️ Data Sources & Refresh Log": page_sources,
}
