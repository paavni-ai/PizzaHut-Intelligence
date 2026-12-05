"""Findings: an automated audit of how Pizza Hut appears on the delivery platforms against its rivals.

Each check looks at data the collectors already store and returns either a finding (with the rows that
prove it, an owner, a suggested next step and the run records behind it) or a pass. Nothing here is
estimated from outside data: a check that cannot be evaluated is reported as such, not guessed."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional

import pandas as pd

from src.live import store
from src.live.analysis import (COMPETITORS, PH, comparison, is_minor_offer, label, promotion_status,
                               sources_age_hours, summarize_moves)
from src.live.decisions import area_position, discount_depth, scope

SEVERITY_ORDER = {"high": 0, "medium": 1, "info": 2}
STALE_HOURS = 30


@dataclass
class Check:
    id: str
    title: str
    owner: str
    passed: bool
    severity: str                       # high | medium | info (ignored when passed)
    summary: str
    rows: list[dict] = field(default_factory=list)   # evidence rows shown to the reader
    action: str = ""
    caveat: str = ""
    runs: list[int] = field(default_factory=list)    # live_runs ids that hold the raw evidence
    pass_title: str = ""

    @property
    def shown_title(self) -> str:
        return self.pass_title if self.passed and self.pass_title else self.title

    def message(self, observed: str = "") -> str:
        lines = [f"[{self.severity.upper()}] {self.shown_title}", f"Owner: {self.owner}"
                 + (f" · Observed: {observed}" if observed else ""), "", self.summary]
        for r in self.rows[:8]:
            lines.append("  - " + "; ".join(f"{k}: {v}" for k, v in r.items()))
        if self.action:
            lines += ["", f"Suggested next step: {self.action}"]
        if self.caveat:
            lines.append(f"Note: {self.caveat}")
        if self.runs:
            lines.append("Evidence: collection runs " + ", ".join(f"#{r}" for r in sorted(set(self.runs))[:10]))
        return "\n".join(lines)


PASS_TITLES = {
    "delivery_fee": "Delivery fee is level with rivals", "eta": "Delivery time is level with rivals",
    "rating": "Ratings are level with rivals", "visibility": "List position is healthy",
    "availability": "Pizza Hut is shown as open", "item_availability": "Menu items are available",
    "price_consistency": "Prices are consistent across areas", "price_position": "Menu prices are close to rivals'",
    "data_health": "Data is fresh",
}


def _fee(v: Any) -> str:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return "not shown"
    return "Free" if f == 0 else f"AED {f:g}"


def _runs(df: pd.DataFrame, col: str = "run_id") -> list[int]:
    return sorted({int(x) for x in df[col].dropna()}) if not df.empty and col in df else []


def run_checks(menu: pd.DataFrame, fees: pd.DataFrame, listings: pd.DataFrame, promos: pd.DataFrame,
               status: pd.DataFrame, moves: pd.DataFrame, sources: pd.DataFrame,
               run_map: Optional[dict] = None, listing_history: Optional[pd.DataFrame] = None) -> list[Check]:
    run_map = run_map or {}
    out: list[Check] = []

    # ---- Platform exposure across the scanned areas (Talabat listing scan) -------------------------------
    core = scope(listings, False) if not listings.empty else listings
    ap = area_position(core) if not core.empty else pd.DataFrame()
    ap_all = area_position(listings) if not listings.empty else pd.DataFrame()
    hut_l = listings[listings["Brand"] == PH] if not listings.empty else listings
    n_areas = len(ap)

    def hut_runs(areas: list[str]) -> list[int]:
        return _runs(hut_l[hut_l["area_name"].isin(areas)])

    if n_areas:
        fl = ap[ap["Fee gap"] > 0.5]
        out.append(Check(
            "delivery_fee", "Pizza Hut's delivery fee is higher than rivals'", "Aggregator & partnerships", fl.empty,
            "high" if len(fl) >= n_areas / 2 else "medium",
            (f"Talabat shows Pizza Hut's delivery fee at {_fee(fl['Hut fee'].median())} in {len(fl)} of {n_areas} scanned areas; "
             f"the median core rival (Domino's, Papa John's, Freedom) shows {_fee(fl['Rival median fee'].median())}.")
            if not fl.empty else "Pizza Hut's delivery fee is at or below the rival median in every scanned area.",
            [{"Area": a, "Pizza Hut fee": _fee(h), "Rival median": _fee(m)}
             for a, h, m in zip(fl["Area"], fl["Hut fee"], fl["Rival median fee"])],
            "Raise it with the Talabat account team: a delivery-fee subsidy, a free-delivery basket threshold, or a fee-parity test in the "
            "worst areas (see Area map).",
            "The fee is what Talabat displays on the area listing; it can differ by customer, time and active promotions.",
            hut_runs(list(fl["Area"]))))

        sl = ap[ap["ETA gap"] >= 10]
        out.append(Check(
            "eta", "Pizza Hut's delivery time is slower than rivals'", "Operations", sl.empty,
            "high" if len(sl) >= n_areas / 2 else "medium",
            (f"In {len(sl)} of {n_areas} areas Talabat estimates Pizza Hut at least 10 minutes slower than the median core rival "
             f"(median gap {sl['ETA gap'].median():.0f} min).") if not sl.empty
            else "Pizza Hut's estimated delivery time is within 10 minutes of the rival median everywhere.",
            [{"Area": a, "Pizza Hut (min)": h, "Rival median (min)": m, "Gap (min)": g}
             for a, h, m, g in zip(sl["Area"], sl["Hut ETA (min)"], sl["Rival median ETA"], sl["ETA gap"])],
            "Check dispatch and prep times in the slowest areas, and whether the displayed estimate is padded.",
            "ETAs are Talabat's own estimate at the moment of collection, not measured delivery times.",
            hut_runs(list(sl["Area"]))))

        rt = ap[ap["Rating gap"] <= -0.3]
        out.append(Check(
            "rating", "Pizza Hut is rated lower than rivals in some areas", "Customer experience", rt.empty, "medium",
            (f"Pizza Hut's Talabat rating is at least 0.3 below the rival median in {len(rt)} of {n_areas} areas.") if not rt.empty
            else "Pizza Hut's Talabat rating is within 0.3 of the rival median in every scanned area.",
            [{"Area": a, "Pizza Hut": h, "Rival median": m} for a, h, m in zip(rt["Area"], rt["Hut rating"], rt["Rival median rating"])],
            "Review recent low ratings for those branches; ratings affect where Talabat lists a restaurant.", "", hut_runs(list(rt["Area"]))))

    if not ap_all.empty:
        vis = ap_all[ap_all["Rivals ranked above Hut"] >= 3]
        out.append(Check(
            "visibility", "Several rivals are listed above Pizza Hut", "Aggregator & partnerships", vis.empty, "medium",
            (f"In {len(vis)} areas, 3 or more tracked rival chains appear above Pizza Hut in Talabat's pizza list.") if not vis.empty
            else "Fewer than 3 tracked rivals are listed above Pizza Hut in every scanned area.",
            [{"Area": a, "Pizza Hut position": f"{int(r)} of {int(n)}", "Rivals above": int(k)}
             for a, r, n, k in zip(vis["Area"], vis["Hut rank"], vis["Listed"], vis["Rivals ranked above Hut"])],
            "Ask Talabat how list position is decided in these areas, and what a placement upgrade would cost.",
            "List order may reflect paid placement or Talabat's own ranking; the collected data does not say which.",
            hut_runs(list(vis["Area"]))))

    # ---- Availability: shown Open? ----------------------------------------------------------------------
    if not hut_l.empty:
        closed = hut_l[hut_l["open_status"].fillna("Open").str.lower() != "open"]
        rows = []
        for r in closed.itertuples():
            rivals_open = int(((listings["area_name"] == r.area_name) & (listings["Brand"] != PH)
                               & (listings["open_status"].fillna("Open").str.lower() == "open")).sum())
            rows.append({"Area": r.area_name, "Pizza Hut shown as": r.open_status, "Rivals shown Open": rivals_open})
        extra = ""
        if listing_history is not None and not listing_history.empty:
            hh = listing_history[listing_history["Brand"] == PH]
            if len(hh):
                share = (hh["open_status"].fillna("Open").str.lower() != "open").mean() * 100
                extra = f" Across {hh['observed_at'].nunique()} scans, Pizza Hut was not shown Open {share:.1f}% of the time."
        out.append(Check(
            "availability", "Pizza Hut is shown as not open", "Operations", closed.empty,
            "high" if any(x["Rivals shown Open"] >= 2 for x in rows) else "medium",
            (f"Talabat shows Pizza Hut as not open in {len(closed)} area(s) while rivals are open.{extra}") if not closed.empty
            else f"Pizza Hut is shown as Open in all {len(hut_l)} scanned areas.{extra}",
            rows, "Confirm whether the branch really was closed or paused, and check for a status-sync fault with the platform.",
            "Status is a snapshot at collection time.", _runs(closed)))

    # ---- Menu integrity on Talabat ----------------------------------------------------------------------
    hut_m = menu[(menu["Brand"] == PH) & (menu["platform_code"] == "talabat")] if not menu.empty else menu
    if not hut_m.empty:
        unavail = hut_m[hut_m["is_available"].fillna(1).astype(int) == 0].drop_duplicates(["item_name", "area_name"])
        out.append(Check(
            "item_availability", "Pizza Hut items are listed as unavailable", "Aggregator & partnerships", unavail.empty, "medium",
            (f"{len(unavail)} Pizza Hut item listings are marked unavailable on Talabat.") if not unavail.empty
            else f"All {hut_m['item_name'].nunique()} Pizza Hut menu items scanned on Talabat are available.",
            [{"Item": r.item_name, "Area": r.area_name} for r in unavail.head(12).itertuples()],
            "Check stock sync between the point of sale and the platform.", "", _runs(unavail)))
        k = hut_m[hut_m["compare_key"].notna() & hut_m["price"].notna()]
        if k["area_name"].nunique() > 1:
            g = k.groupby(["compare_key", "area_name"])["price"].min().unstack()
            diff = g[g.nunique(axis=1) > 1]
            out.append(Check(
                "price_consistency", "The same Pizza Hut item has different prices in different areas", "Pricing & revenue", diff.empty,
                "medium",
                (f"{len(diff)} matched Pizza Hut items are priced differently between measured areas on Talabat.") if not diff.empty
                else f"All {len(g)} matched Pizza Hut items have the same Talabat price in every measured area.",
                [{"Item": i, **{c: v for c, v in r.items()}} for i, r in diff.head(8).iterrows()],
                "Confirm the difference is intended (zone pricing) and not a menu-sync error.", "", _runs(hut_m.head(1))))

    # ---- Price position ---------------------------------------------------------------------------------
    if not menu.empty:
        table = comparison(menu, brands=[PH, *COMPETITORS])
        gap = table.dropna(subset=["Gap (%)"]) if "Gap (%)" in table.columns else pd.DataFrame()
        pz = gap[gap["compare_key"].str.startswith("pizza|")] if not gap.empty else gap
        if not pz.empty:
            med = float(pz["Gap (%)"].median())
            top = pz.sort_values("Gap (%)", ascending=False).head(5)
            out.append(Check(
                "price_position", "Pizza Hut's menu prices sit above the cheapest rival", "Pricing & revenue", med <= 10, "medium",
                f"Across {len(pz)} pizzas sold by Pizza Hut and a core rival, Pizza Hut is a median {med:+.0f}% above the cheapest rival on any platform.",
                [{"Item": i, "Gap (AED)": a, "Gap (%)": p, "Cheapest rival": c}
                 for i, a, p, c in zip(top["Item"], top["Gap (AED)"], top["Gap (%)"], top["Cheapest rival"])],
                "Decide whether the premium is intended. The Basket checkout page shows what a shopper pays after fees.",
                "Pizza Hut is premium-positioned, so a premium is not automatically a problem. Whether it costs orders needs Americana's own sales data, which this tool does not have.",
                _runs(menu[(menu["Brand"] == PH)].head(1), "run_id")))

    # ---- Rival moves ------------------------------------------------------------------------------------
    rm = moves[moves["Brand"] != PH] if not moves.empty else moves
    summ = summarize_moves(rm)
    for r in summ[summ["items"] >= 5].itertuples():
        sub = rm[(rm["Brand"] == r.Brand) & (rm["Platform"] == r.Platform)]
        sub = sub[(sub["current_price"] < sub["previous_price"]) == (r.direction == "cut")].drop_duplicates(["item_name", "size_label"])
        rid = run_map.get((r.Brand, r.Platform))
        out.append(Check(
            f"campaign_{r.direction}_{r.Brand}_{r.Platform}", f"{r.Brand}: {'discount started' if r.direction == 'cut' else 'discount ended'} on {r.Platform}",
            "Marketing", False, "medium" if r.direction == "cut" else "info", r.headline[0].upper() + r.headline[1:] + ".",
            [{"Item": a, "Was": b, "Now": c} for a, b, c in zip(sub["item_name"].head(8), sub["previous_price"].head(8), sub["current_price"].head(8))],
            "Check whether a response is needed on the matching Pizza Hut items." if r.direction == "cut"
            else "A rival's prices returned to regular: a window to promote value against them.",
            "Inferred from the size and pattern of the price change; the platform does not label it as a campaign.",
            [rid] if rid else []))

    if not status.empty and not promos.empty:
        new = status[(status["status"] == "New") & (status["Brand"] != PH) & ~status["title"].map(is_minor_offer)]
        if not new.empty:
            rp = promos[(promos["Brand"] != PH) & promos["title"].str.replace(r":\s*AED.*$", "", regex=True).isin(new["title"])]
            out.append(Check(
                "new_offers", "Rivals launched new offers", "Marketing", False, "info",
                f"{len(new)} new rival offers appeared in the last 26 hours, from {new['Brand'].nunique()} brand(s).",
                [{"Brand": b, "Offer": t[:70], "Platform": p} for b, t, p in zip(new["Brand"].head(8), new["title"].head(8), new["Platform"].head(8))],
                "Review the offers for anything that overlaps a planned Pizza Hut campaign.",
                "'New' means first seen by the collector, not the brand's announcement date.", _runs(rp.drop_duplicates("title").head(10))))

    dd = discount_depth(menu[menu["Brand"] != PH]) if not menu.empty else pd.DataFrame()
    if not dd.empty:
        base = dd[(dd["Share of menu on sale %"] >= 90) & (dd["Median discount %"] >= 25)]
        if not base.empty:
            out.append(Check(
                "always_on", "Some rivals discount their entire menu", "Marketing", False, "info",
                "; ".join(f"{r['Brand']}: {r['Share of menu on sale %']:.0f}% of the menu on sale, median {r['Median discount %']:.0f}% off"
                          for _, r in base.iterrows()) + ".",
                [{"Brand": r["Brand"], "Items on sale": int(r["Items on sale"]), "Median discount %": r["Median discount %"]} for _, r in base.iterrows()],
                "Treat their sale price as the everyday price when comparing; the raw records are kept as evidence.",
                "A discount on every item may be a standing price, not a campaign.", []))

    # ---- Data health ------------------------------------------------------------------------------------
    stale = []
    if not sources.empty:
        worked = sources[sources["last_success_at"].notna()]
        stale = [f"{r.Brand} · {r.Platform} · {r.area_name}" for r in worked.itertuples()
                 if (sources_age_hours(r.last_success_at) or 0) > STALE_HOURS]
    out.append(Check(
        "data_health", "Some data sources are out of date", "Data & engineering", not stale, "medium",
        f"{len(stale)} source(s) have not refreshed in {STALE_HOURS} hours." if stale else "Every source that works was refreshed in the last 30 hours.",
        [{"Source": s_} for s_ in stale[:10]], "Check the collection job and the source's response in Data status.", "", []))
    for c in out:
        c.pass_title = PASS_TITLES.get(c.id, "")
    return sorted(out, key=lambda c: (c.passed, SEVERITY_ORDER.get(c.severity, 3)))


def latest_run_map(run_log: pd.DataFrame) -> dict:
    """(brand label, platform label) -> id of the latest successful run, for linking evidence."""
    if run_log.empty:
        return {}
    ok = run_log[run_log["status"].isin(["ok", "partial"])].sort_values(["started_at", "id"], ascending=False)
    ok = ok.drop_duplicates(["brand_code", "platform_code"])
    return {(store.BRANDS.get(r.brand_code, r.brand_code), "Talabat" if r.platform_code == "talabat" else "Brand website"): int(r.id)
            for r in ok.itertuples()}


def collect_checks() -> list[Check]:
    """Load everything straight from the store (no Streamlit) and run every check. Used by the briefing."""
    menu = label(pd.DataFrame(store.get_latest_menu()))
    fees = label(pd.DataFrame(store.get_latest_fees()))
    listings = label(pd.DataFrame(store.get_latest_listings()))
    promos = label(pd.DataFrame(store.get_latest_promotions()))
    moves = label(pd.DataFrame(store.get_price_changes(days=26 / 24)))
    sources = label(pd.DataFrame(store.get_sources_status()))
    hist = label(pd.DataFrame(store.get_listing_history(30)))
    runlog = pd.DataFrame(store.get_run_log(600))
    return run_checks(menu, fees, listings, promos, promotion_status(), moves, sources, latest_run_map(runlog), hist)
