"""Findings, Evidence locker, Bundle value, Data & calendar, and How numbers are made."""
from __future__ import annotations

import hashlib
from typing import Any

import altair as alt
import pandas as pd
import streamlit as st

from src.live import bundles, export, store
from src.live import decision_ui as du
from src.live.analysis import PH, label as _label
from src.live.findings import Check, STALE_HOURS, SEVERITY_ORDER, latest_run_map, run_checks
from src.live.ui import (INK, MUTED, _empty_state, _fees, _fmt_age, _menu, _moves, _promo_life, _promos, _sources,
                         _stale_notice, aed, esc, page_header, section)

RED, GREEN = "#C8102E", "#1baf7a"


@st.cache_data(ttl=1800, show_spinner="Running the audit…")
def _checks() -> list[Check]:
    menu, fees, promos, sources = _menu(), _fees(), _promos(), _sources()
    listings = du._listings()
    hist = _label(pd.DataFrame(store.get_listing_history(30)))
    runlog = pd.DataFrame(store.get_run_log(600))
    return run_checks(menu, fees, listings, promos, _promo_life(), _moves(26 / 24), sources, latest_run_map(runlog), hist)


@st.cache_data(ttl=1800, show_spinner=False)
def _run_rows(ids: tuple) -> pd.DataFrame:
    return _label(pd.DataFrame(store.get_runs(list(ids))))


@st.cache_data(ttl=600, show_spinner=False)
def _run_log() -> pd.DataFrame:
    return _label(pd.DataFrame(store.get_run_log(300)))


def _short(h: Any) -> str:
    return "—" if h is None or pd.isna(h) or not str(h) else f"{str(h)[:10]}…"


# ---------------------------------------------------------------------------
# Findings
# ---------------------------------------------------------------------------
def _finding_card(c: Check, observed: str) -> None:
    chip = {"high": '<span class="chip-up">High priority</span>', "medium": '<span class="chip-mid">Medium</span>',
            "info": '<span class="tag">For information</span>'}[c.severity]
    with st.container(border=True):
        st.markdown(f'<div class="f-head">{chip}<span class="f-owner">{esc(c.owner)}</span></div>'
                    f'<div class="f-title">{esc(c.title)}</div><div class="f-sum">{esc(c.summary)}</div>'
                    + (f'<div class="f-next"><b>Next step</b>{esc(c.action)}</div>' if c.action else ""), unsafe_allow_html=True)
        with st.expander("Evidence"):
            if c.rows:
                st.dataframe(pd.DataFrame(c.rows[:30]), hide_index=True, width="stretch")
            runs = _run_rows(tuple(c.runs[:12])) if c.runs else pd.DataFrame()
            if not runs.empty:
                view = runs.assign(Collected=runs["started_at"].map(_fmt_age), **{"SHA-256": runs["raw_sha256"].map(_short),
                                   "Raw kept": runs["has_raw"].map(lambda v: "Yes" if v else "Fingerprint only")})
                st.dataframe(view[["id", "Brand", "Platform", "area_name", "Collected", "status", "SHA-256", "Raw kept"]]
                             .rename(columns={"id": "Run", "area_name": "Area", "status": "Result"}), hide_index=True, width="stretch")
                kept = runs[runs["has_raw"] == True]  # noqa: E712
                if not kept.empty and st.button("Open the first run in the Evidence locker", key=f"ev_{c.id}"):
                    st.session_state["ev_run"] = int(kept.iloc[0]["id"])
                    du._go("Evidence locker")
            if c.caveat:
                st.caption("Note: " + c.caveat)
        with st.expander("Copy as message"):
            st.code(c.message(observed), language=None)


def page_findings() -> None:
    page_header("Findings", "What needs attention today",
                "An automated audit of how Pizza Hut appears on the delivery platforms against its rivals. "
                "Every finding has an owner, a next step and the saved evidence behind it.")
    menu = _menu()
    if menu.empty:
        _empty_state()
        return
    _stale_notice()
    checks = _checks()
    findings = [c for c in checks if not c.passed]
    clear = [c for c in checks if c.passed]
    high = sum(c.severity == "high" for c in findings)
    observed = _fmt_age(menu["run_at"].max()) if "run_at" in menu else "—"
    du._kpi([("Needs attention", str(len(findings)), f"{high} high priority", "bad" if high else ""),
             ("Checks with nothing to report", f"{len(clear)} of {len(checks)}", "no action needed", "good" if clear else ""),
             ("Prices checked", f"{len(menu):,}", f"{menu['area_name'].nunique()} areas · {menu['Brand'].nunique()} brands"),
             ("Last collection", observed, "refreshed every 6 hours")])
    owners = sorted({c.owner for c in findings})
    st.write("")
    pick = st.pills("Show findings for", ["Everyone", *owners], default="Everyone", key="f_owner") or "Everyone"
    shown = [c for c in findings if pick == "Everyone" or c.owner == pick]
    if not shown:
        st.success("Nothing needs attention for this team.")
    for c in shown:
        _finding_card(c, observed)
    if clear:
        with st.expander(f"{len(clear)} checks with nothing to report"):
            for c in clear:
                st.markdown(f"✓ **{c.shown_title}** — {c.summary}")
    st.caption("Findings come from what Talabat and rival brand sites show customers. They do not include Americana's sales, so "
               "they say what customers see, not what it costs in orders. See “How numbers are made”.")


# ---------------------------------------------------------------------------
# Evidence locker
# ---------------------------------------------------------------------------
def page_evidence() -> None:
    page_header("Evidence", "Evidence locker",
                "Every collection run with the fingerprint of the raw response it read. Download the original, or verify "
                "that it still matches its fingerprint.")
    log = _run_log()
    if log.empty:
        st.info("No collection has run against this database yet.")
        return
    log = log.assign(label=lambda d: [f"#{r.id} · {_fmt_age(r.started_at)} · {r.Brand} · {r.Platform} · {r.area_name} · {r.status}"
                                      for r in d.itertuples()])
    ids = list(log["id"])
    want = st.session_state.get("ev_run")
    idx = ids.index(want) if want in ids else 0
    kept_only = st.toggle("Only runs whose raw response is still kept", value=True, key="ev_kept")
    pool = log[log["has_raw"] == True] if kept_only else log  # noqa: E712
    pool_ids = list(pool["id"]) or ids
    sel = st.selectbox("Collection run", pool_ids, index=pool_ids.index(want) if want in pool_ids else 0,
                       format_func=lambda i: log.loc[log["id"] == i, "label"].iloc[0], key="ev_select")
    row = log[log["id"] == sel].iloc[0]
    du._kpi([("Run", f"#{sel}", f"{row['Brand']} · {row['Platform']}"), ("Area", str(row["area_name"]), str(row["status"])),
             ("Items read", str(int(row["items_count"] or 0)), f"{int(row['promos_count'] or 0)} offers"),
             ("HTTP status", str(int(row["http_status"])) if pd.notna(row["http_status"]) else "—", "from the source")])
    st.markdown(f"**Fingerprint (SHA-256):** `{row['raw_sha256'] if pd.notna(row['raw_sha256']) else 'none stored'}`  \n**Source:** {row['source_url'] or '—'}  \n"
                f"**Collected:** {row['started_at']}")
    raw = store.get_raw_snapshot(int(sel)) if row["has_raw"] else None
    if raw is None:
        st.info(f"The raw response is no longer kept (responses are kept for {store.RAW_RETENTION_DAYS} days). "
                "The fingerprint above is retained.")
    else:
        c = st.columns(3)
        c[0].download_button(f"Download raw response ({len(raw):,} bytes)", raw, file_name=f"run_{sel}.txt", key="ev_dl")
        if c[1].button("Verify against fingerprint", key="ev_verify"):
            ok = hashlib.sha256(raw).hexdigest() == row["raw_sha256"]
            (st.success if ok else st.error)("The stored response matches its fingerprint: it has not been altered since collection."
                                             if ok else "The stored response does NOT match its fingerprint.")
        with st.expander("Preview the first part of the response"):
            st.code(raw[:4000].decode("utf-8", "replace"), language=None)
    section("Recent runs")
    st.dataframe(log.assign(Collected=log["started_at"].map(_fmt_age), **{"SHA-256": log["raw_sha256"].map(_short),
                 "Raw kept": log["has_raw"].map(lambda v: "Yes" if v else "No")})
                 [["id", "Collected", "Brand", "Platform", "area_name", "status", "items_count", "SHA-256", "Raw kept"]]
                 .rename(columns={"id": "Run", "area_name": "Area", "status": "Result", "items_count": "Items"}),
                 hide_index=True, width="stretch", height=360)


# ---------------------------------------------------------------------------
# Bundle value
# ---------------------------------------------------------------------------
@st.cache_data(ttl=1800, show_spinner=False)
def _bundles() -> tuple[pd.DataFrame, pd.DataFrame]:
    return bundles.bundle_table(_promos(), _menu())


def page_bundles() -> None:
    page_header("Menu & offers", "Bundle value",
                "What each multi-pizza offer costs per pizza, so Pizza Hut's value deals can be compared with rivals' on one scale. "
                "Contents are read from each offer's own text.")
    ok, bad = _bundles()
    if ok.empty:
        _empty_state()
        return
    c = st.columns([2, 2, 1])
    sizes = [s for s in ("large", "medium", "small", "not stated") if s in set(ok["Size"])]
    size = c[0].radio("Pizza size", sizes, horizontal=True, format_func=str.title, key="bv_size")
    extras = c[1].radio("Includes", ["Any", "Pizza only", "With sides or drinks"], horizontal=True, key="bv_extras")
    allc = c[2].toggle("All chains", value=False, key="bv_all", help="Off: Pizza Hut, Domino's, Papa John's, Freedom Pizza")
    d = ok[ok["Size"] == size]
    if extras == "Pizza only":
        d = d[d["Extras"] == "pizza only"]
    elif extras == "With sides or drinks":
        d = d[d["Extras"] != "pizza only"]
    if not allc:
        d = d[d["Brand"].isin([PH, "Domino's", "Papa John's", "Freedom Pizza"])]
    d = d.sort_values("AED per pizza").drop_duplicates(["Brand", "Offer", "AED per pizza"])
    if d.empty:
        st.info("No readable offers match these choices.")
    else:
        hut, riv = d[d["Brand"] == PH], d[d["Brand"] != PH]
        cards = []
        if not hut.empty:
            cards.append(("Pizza Hut's best", aed(hut["AED per pizza"].min()) + " / pizza", str(hut.iloc[0]["Offer"])[:40], ""))
        if not riv.empty:
            cards.append(("Cheapest rival", aed(riv["AED per pizza"].min()) + " / pizza", f"{riv.iloc[0]['Brand']} · {str(riv.iloc[0]['Offer'])[:30]}", ""))
        if not hut.empty and not riv.empty:
            g = hut["AED per pizza"].min() - riv["AED per pizza"].min()
            cards.append(("Gap", f"{g:+.2f} AED", "Pizza Hut is dearer per pizza" if g > 0 else "Pizza Hut is cheaper per pizza", "bad" if g > 0 else "good"))
        cards.append(("Readable offers", str(len(d)), f"{len(bad)} more could not be read"))
        du._kpi(cards)
        d = d.assign(Label=d["Brand"] + " · " + d["Offer"].str.slice(0, 44))
        order = list(d["Label"])
        base = alt.Chart(d.head(24)).encode(y=alt.Y("Label:N", sort=order, title=None, axis=alt.Axis(labelLimit=330, labelColor=INK, ticks=False, domain=False)))
        bars = base.mark_bar(size=16, cornerRadiusEnd=3).encode(
            x=alt.X("AED per pizza:Q", title="AED per pizza"),
            color=alt.condition(alt.datum.Brand == PH, alt.value(RED), alt.value("#CFC7BC")),
            tooltip=["Brand", "Platform", "Offer", "Price", "Pizzas", "Extras", alt.Tooltip("AED per pizza:Q", format=".2f")])
        txt = base.mark_text(align="left", dx=5, fontWeight=600, fontSize=12).encode(x="AED per pizza:Q", text=alt.Text("AED per pizza:Q", format=".2f"))
        with st.container(border=True):
            st.altair_chart((bars + txt).properties(height=min(len(d), 24) * 30 + 30), width="stretch")
        st.dataframe(d[["Brand", "Platform", "Offer", "Price", "Pizzas", "Extras", "AED per pizza", "From"]], hide_index=True, width="stretch",
                     column_config={"Price": st.column_config.NumberColumn(format="AED %.2f"), "AED per pizza": st.column_config.NumberColumn(format="AED %.2f")})
    st.caption("Offers with sides or drinks cost more per pizza because they include more; use “Pizza only” for like-for-like. "
               "Where an offer says “each” or “when you buy”, its price is already per pizza.")
    if not bad.empty:
        with st.expander(f"{len(bad)} offers could not be read (the text does not say how many pizzas)"):
            st.dataframe(bad.sort_values(["Brand", "Offer"]), hide_index=True, width="stretch")


# ---------------------------------------------------------------------------
# Data & calendar
# ---------------------------------------------------------------------------
@st.cache_data(ttl=1800, show_spinner="Preparing files…")
def _export_files() -> tuple[bytes, str, dict]:
    data = export.frames()
    return export.csv_zip(data), export.build_ics(_promo_life()), {k: len(v) for k, v in data.items()}


def page_data() -> None:
    page_header("Data", "Data and calendar",
                "The same data in other teams' tools: CSV tables for Power BI or Excel, and a calendar of rival offers for Outlook.")
    zip_bytes, ics, counts = _export_files()
    a, b = st.columns(2)
    with a, st.container(border=True):
        st.markdown("**Tables for Power BI and Excel**")
        st.caption("Latest collection per source, one CSV per table. Every row carries the run number of its evidence.")
        st.download_button("Download tables (.zip)", zip_bytes, file_name="pizza_market_tables.zip", key="dl_zip")
        st.dataframe(pd.DataFrame({"File": list(counts), "Rows": list(counts.values())}), hide_index=True, width="stretch")
        st.caption("Power BI: Get data → Text/CSV → pick a file from the unzipped folder.")
    with b, st.container(border=True):
        st.markdown("**Rival offers calendar for Outlook**")
        n = ics.count("BEGIN:VEVENT")
        st.caption(f"{n} rival offers as all-day events, from first sighting to last. Minor items such as drinks and sauces are left out.")
        st.download_button("Download calendar (.ics)", ics.encode(), file_name="rival_offers.ics", mime="text/calendar", key="dl_ics")
        st.caption("Outlook: Add calendar → Upload from file. Re-download to refresh; this is a file, not a live subscription.")
    section("Run it on a schedule")
    st.markdown("The same files can be written by the command below (for example from the existing collection job), then placed in a "
                "shared SharePoint or network folder that Power BI reads from.")
    st.code("python -m src.live.export --out export", language="bash")
    st.markdown("**What each table holds**")
    st.dataframe(pd.DataFrame([
        ("prices.csv", "Every menu item and size per brand, platform and area, as displayed (AED), with the cross-brand matching key."),
        ("fees.csv", "Delivery, service and small-order fees, minimum order and delivery estimate per source."),
        ("area_listings.csv", "Each brand's position, rating, fee, minimum and open status in every scanned Talabat area."),
        ("offers.csv", "Offers shown by each brand, with price, discount and code where stated.")],
        columns=["File", "Contents"]), hide_index=True, width="stretch")


# ---------------------------------------------------------------------------
# How numbers are made
# ---------------------------------------------------------------------------
def page_method() -> None:
    page_header("Trust", "How every number is made",
                "What we collect, how each figure is calculated, and what this tool cannot see. Read this before quoting a number.")
    menu, src = _menu(), _sources()
    if not menu.empty:
        first = pd.to_datetime(_run_log()["started_at"], utc=True).min() if not _run_log().empty else None
        du._kpi([("Price rows", f"{len(menu):,}", f"{menu['Brand'].nunique()} brands"), ("Areas", str(menu['area_name'].nunique()), "with full menus"),
                 ("Sources", str(len(src)), "tracked every 6 hours"),
                 ("History", f"{(pd.Timestamp.now(tz='UTC') - first).days + 1} days" if first is not None else "—", "trends need weeks")])
    section("Where the data comes from")
    st.markdown("- **Talabat:** the pizza list for 17 UAE delivery areas (position, rating, fee, minimum, estimate, open status) and full menus for "
                "Dubai Marina and Downtown Dubai.\n- **Brand websites:** Domino's, Papa John's and Freedom Pizza menus, fees and offers.\n"
                "- Every run keeps the raw response it read, with a SHA-256 fingerprint, in the Evidence locker.")
    section("How the numbers are calculated")
    st.markdown("- **Price of an item:** the cheapest matching listing on that channel, after any discount shown, in AED.\n"
                "- **Cross-brand matching:** a pizza matches only when recipe and size are both recognisable; premium variants and "
                "meal boxes are never forced together.\n- **What a shopper pays:** items + delivery + service + small-order fees, as each platform displays them.\n"
                "- **Gap %:** Pizza Hut's lowest price divided by the cheapest rival's, minus 1. Positive means Pizza Hut is dearer.\n"
                "- **Campaign start or end:** inferred when 5 or more items move together by 10% or more. The platform does not label these.\n"
                "- **Bundle value:** AED per pizza from the offer text; offers that do not state the pizza count are listed as unreadable.")
    section("When a finding is raised")
    st.dataframe(pd.DataFrame([
        ("Delivery fee", "Pizza Hut's fee more than AED 0.50 above the core-rival median in an area"),
        ("Delivery time", "10 or more minutes slower than the core-rival median"),
        ("Rating", "0.3 or more below the core-rival median"),
        ("List position", "3 or more tracked rivals listed above Pizza Hut"),
        ("Open status", "Pizza Hut shown as anything other than Open"),
        ("Price position", "Median premium over the cheapest rival above 10%"),
        ("Campaign", "5 or more items repriced together"),
        ("Data freshness", f"A working source not refreshed in {STALE_HOURS} hours")], columns=["Check", "Raised when"]),
        hide_index=True, width="stretch")
    section("What this tool cannot see")
    st.markdown("- **Americana's own sales, orders, margins or customers.** It shows what customers see, not what it costs in orders.\n"
                "- **Pizza Hut's own website and Deliveroo, Careem and Noon:** they block automated access, so they are not collected.\n"
                "- **Whether a Talabat list position is paid for.** The platform's “sponsored” marker is the same for every listing, so it is not used.\n"
                f"- **Raw responses older than {store.RAW_RETENTION_DAYS} days.** Their fingerprints are kept.\n"
                "- **Long trends.** History starts at the first collection.")
    st.caption("If a number here looks wrong, open its evidence from the Findings page and compare it with the platform.")
