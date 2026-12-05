"""Decision tools for Pizza Hut UAE: what a shopper actually pays, where Hut is exposed, what an offer
would cost, and whether a pilot pays back. Pure pandas/dataclasses (no Streamlit) so the briefing,
tests and UI share one implementation.

Everything computed from collected data is labelled as such. Anything that needs a number the
collectors cannot see (food cost, commission, uplift) is an explicit user assumption (`Pilot`)."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, replace
from typing import Any, Iterable, Optional

import numpy as np
import pandas as pd

PH = "Pizza Hut"
CORE_RIVALS = ["Domino's", "Papa John's", "Freedom Pizza"]

# Pizza-only baskets: sides are sold in different pack sizes per brand, so matching them would
# compare unlike quantities. Custom baskets may still add them (the UI warns).
PRESET_BASKETS: dict[str, dict[str, int]] = {
    "Solo lunch": {"pizza|pepperoni|small": 1},
    "Dinner for two": {"pizza|pepperoni|medium": 1, "pizza|margherita|medium": 1},
    "Family trio": {"pizza|pepperoni|large": 1, "pizza|margherita|large": 1, "pizza|veggie|large": 1},
    "Premium large": {"pizza|supreme|large": 2},
}

# Approximate centre of each Talabat delivery area in the market scan (for the map only).
AREA_COORDS: dict[str, tuple[float, float]] = {
    "Dubai Marina": (25.080, 55.140), "Downtown Dubai": (25.197, 55.274), "JLT": (25.069, 55.145),
    "Business Bay": (25.185, 55.262), "Al Barsha": (25.112, 55.200), "JVC": (25.060, 55.209),
    "Mirdif": (25.222, 55.420), "Dubai Silicon Oasis": (25.119, 55.380),
    "Al Reem Island": (24.497, 54.403), "Al Khalidiyah": (24.469, 54.350), "Khalifa City": (24.420, 54.580),
    "Al Majaz": (25.322, 55.381), "Al Taawun": (25.311, 55.383), "Al Nuaimia": (25.388, 55.452),
    "Al Nakheel": (25.790, 55.960), "Al Jimi": (24.236, 55.720), "Fujairah City": (25.122, 56.337),
}
EMIRATES = {"DXB": "Dubai", "AUH": "Abu Dhabi", "AAN": "Al Ain", "SHJ": "Sharjah", "AJM": "Ajman",
            "RAK": "Ras Al Khaimah", "FUJ": "Fujairah"}


def _num(v: Any) -> Optional[float]:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) else f


# ---------------------------------------------------------------------------
# Checkout: what the shopper pays for a basket, per channel
# ---------------------------------------------------------------------------
def scope(df: pd.DataFrame, all_chains: bool) -> pd.DataFrame:
    """Pizza Hut plus either the three direct rivals or every tracked chain."""
    if df.empty or all_chains:
        return df
    return df[df["Brand"].isin([PH, *CORE_RIVALS])]


def checkout_total(subtotal: float, fee: dict) -> dict[str, float]:
    """Add the fees a platform charges on top of the items. Unknown fees count as 0 (flagged by caller)."""
    delivery = _num(fee.get("delivery_fee")) or 0.0
    service = _num(fee.get("service_fee")) or 0.0
    pct = _num(fee.get("service_fee_pct"))
    if pct:
        service = max(service, subtotal * pct / 100)
        cap = _num(fee.get("service_fee_cap"))
        if cap:
            service = min(service, cap)
    small = 0.0
    thr = _num(fee.get("small_order_threshold"))
    if thr and subtotal < thr:
        small = _num(fee.get("small_order_fee")) or 0.0
    return {"Delivery": delivery, "Service": service, "Small-order": small,
            "Payable": subtotal + delivery + service + small}


def channel_quotes(menu: pd.DataFrame, fees: pd.DataFrame, basket: dict[str, int],
                   areas: Optional[Iterable[str]] = None) -> pd.DataFrame:
    """One row per brand x platform x area that lists any of the basket's items.

    Items use the cheapest matching listing in that channel. A channel is `Complete` only when it
    lists every item; incomplete channels stay visible but are never ranked."""
    cols = ["Brand", "Platform", "platform_code", "Area", "Channel", "Complete", "Missing", "Items", "Delivery",
            "Service", "Small-order", "Payable", "Minimum order", "Meets minimum", "ETA", "Fees known"]
    if menu.empty or not basket:
        return pd.DataFrame(columns=cols)
    m = menu[menu["price"].notna() & menu["compare_key"].isin(basket)]
    if areas:
        m = m[m["area_name"].isin(list(areas))]
    best = m.groupby(["Brand", "platform_code", "area_name", "compare_key"])["price"].min()
    fee_rows = {}
    if not fees.empty:
        for r in fees.to_dict("records"):
            fee_rows[(r["Brand"], r["platform_code"], r["area_name"])] = r
    out = []
    for (brand, plat, area), grp in best.groupby(level=[0, 1, 2]):
        prices = {k[3]: v for k, v in grp.items()}
        missing = [k for k in basket if k not in prices]
        sub = sum(prices[k] * q for k, q in basket.items() if k in prices)
        fee = fee_rows.get((brand, plat, area), {})
        t = checkout_total(sub, fee)
        minimum = _num(fee.get("minimum_order"))
        out.append({"Brand": brand, "platform_code": plat,
                    "Platform": {"talabat": "Talabat", "direct": "Brand website"}.get(plat, plat), "Area": area,
                    "Channel": f"{brand} · {'Talabat' if plat == 'talabat' else 'Brand website'}",
                    "Complete": not missing, "Missing": missing, "Items": round(sub, 2),
                    "Delivery": t["Delivery"], "Service": t["Service"], "Small-order": t["Small-order"],
                    "Payable": round(t["Payable"], 2), "Minimum order": minimum,
                    "Meets minimum": minimum is None or sub >= minimum,
                    "ETA": fee.get("delivery_eta"), "Fees known": _num(fee.get("delivery_fee")) is not None})
    df = pd.DataFrame(out, columns=cols)
    if df.empty:
        return df
    df["Rank"] = np.nan
    ok = df["Complete"]
    df.loc[ok, "Rank"] = df.loc[ok].groupby("Area")["Payable"].rank(method="min")
    return df.sort_values(["Area", "Complete", "Payable"], ascending=[True, False, True]).reset_index(drop=True)


def hut_vs_field(quotes: pd.DataFrame, area: str) -> Optional[dict[str, Any]]:
    """Pizza Hut against the cheapest rival in one area, with the gap split into items and fees."""
    q = quotes[(quotes["Area"] == area) & quotes["Complete"]]
    hut, riv = q[q["Brand"] == PH], q[q["Brand"] != PH]
    if hut.empty or riv.empty:
        return None
    h, r = hut.sort_values("Payable").iloc[0], riv.sort_values("Payable").iloc[0]
    fees_h = h["Delivery"] + h["Service"] + h["Small-order"]
    fees_r = r["Delivery"] + r["Service"] + r["Small-order"]
    return {"hut": h, "rival": r, "gap": round(h["Payable"] - r["Payable"], 2),
            "items_gap": round(h["Items"] - r["Items"], 2), "fees_gap": round(fees_h - fees_r, 2),
            "median_rival": float(riv["Payable"].median()),
            "rank": int((q["Payable"] < h["Payable"]).sum() + 1), "of": len(q)}


def ways_to_close(f: dict[str, Any]) -> list[dict[str, Any]]:
    """Single-lever options that would bring Hut's payable level with the cheapest rival."""
    gap = f["gap"]
    if gap <= 0:
        return []
    h = f["hut"]
    opts = [{"Lever": "Cut item prices", "Change": f"-AED {gap:.2f} on the basket ({gap / h['Items'] * 100:.1f}%)",
             "Possible": True}]
    opts.append({"Lever": "Waive delivery fee", "Change": f"-AED {min(gap, h['Delivery']):.2f} of AED {h['Delivery']:.2f}",
                 "Possible": h["Delivery"] >= gap - 0.005})
    opts.append({"Lever": "Basket voucher", "Change": f"AED {gap:.2f} off at checkout", "Possible": True})
    return opts


def scenario_grid(menu: pd.DataFrame, fees: pd.DataFrame, baskets: dict[str, dict[str, int]]) -> pd.DataFrame:
    """Hut vs rivals for every basket x measured area; the unit the offer tools work on."""
    rows = []
    for name, basket in baskets.items():
        q = channel_quotes(menu, fees, basket)
        for area in q["Area"].unique() if not q.empty else []:
            f = hut_vs_field(q, area)
            if f:
                rows.append({"Basket": name, "Area": area, "Hut payable": f["hut"]["Payable"],
                             "Hut items": f["hut"]["Items"], "Hut delivery": f["hut"]["Delivery"],
                             "Cheapest rival": f["rival"]["Channel"], "Rival payable": f["rival"]["Payable"],
                             "Rival median": round(f["median_rival"], 2), "Gap to cheapest": f["gap"],
                             "Gap to median": round(f["hut"]["Payable"] - f["median_rival"], 2),
                             "Hut rank": f["rank"], "Channels ranked": f["of"]})
    return pd.DataFrame(rows)


# ---------------------------------------------------------------------------
# Offers
# ---------------------------------------------------------------------------
@dataclass
class Offer:
    kind: str = "flat"          # flat | pct | free_delivery
    value: float = 0.0          # AED off, or % off the items
    min_spend: float = 0.0


def apply_offer(items: float, delivery: float, payable: float, offer: Offer) -> tuple[float, float]:
    """Return (new payable, offer cost to Hut). Offers only fire at or above their minimum spend."""
    if items < offer.min_spend:
        return payable, 0.0
    if offer.kind == "flat":
        cost = min(offer.value, payable)
    elif offer.kind == "pct":
        cost = items * offer.value / 100
    elif offer.kind == "free_delivery":
        cost = delivery
    else:
        cost = 0.0
    return round(payable - cost, 2), round(cost, 2)


def evaluate_offer(grid: pd.DataFrame, offer: Offer, benchmark: str = "Rival median") -> pd.DataFrame:
    if grid.empty:
        return grid
    g = grid.copy()
    res = [apply_offer(r["Hut items"], r["Hut delivery"], r["Hut payable"], offer) for r in g.to_dict("records")]
    g["Payable after offer"], g["Offer cost"] = zip(*res)
    g["Gap after offer"] = (g["Payable after offer"] - g[benchmark]).round(2)
    g["At or below rivals"] = g["Gap after offer"] <= 0.005
    return g


def credit_curve(grid: pd.DataFrame, benchmark: str = "Rival median") -> pd.DataFrame:
    """Share of basket x area scenarios where a flat credit puts Hut at or below the benchmark."""
    if grid.empty:
        return pd.DataFrame(columns=["Credit", "Share"])
    gaps = (grid["Hut payable"] - grid[benchmark]).to_numpy()
    top = max(math.ceil(max(gaps.max(), 0)) + 2, 5)
    xs = np.arange(0, top + 0.25, 0.25)
    return pd.DataFrame({"Credit": xs, "Share": [(gaps <= x + 0.005).mean() for x in xs]})


def credit_for_share(grid: pd.DataFrame, target: float, benchmark: str = "Rival median") -> float:
    gaps = np.sort((grid["Hut payable"] - grid[benchmark]).to_numpy())
    k = max(math.ceil(target * len(gaps)) - 1, 0)
    return float(max(gaps[min(k, len(gaps) - 1)], 0))


def blanket_vs_local(grid: pd.DataFrame, benchmark: str = "Rival median") -> dict[str, float]:
    """Cost per redeemed order of one flat credit sized to cover every scenario vs credits only where needed."""
    gaps = (grid["Hut payable"] - grid[benchmark]).clip(lower=0)
    n = len(gaps)
    blanket = float(gaps.max()) * n
    local = float(gaps.sum())
    return {"scenarios": n, "blanket_credit": float(gaps.max()), "blanket_cost": blanket, "local_cost": local,
            "saving": blanket - local, "saving_pct": (blanket - local) / blanket * 100 if blanket else 0.0}


# ---------------------------------------------------------------------------
# Areas (Talabat market scan: fees, ETA, rating, rank in 17 areas)
# ---------------------------------------------------------------------------
def area_position(listings: pd.DataFrame, basket_items: Optional[dict[str, float]] = None) -> pd.DataFrame:
    """Hut vs the median rival in each scanned area. `basket_items` = {Brand: items subtotal on Talabat};
    when given, payable = those item prices + that area's own delivery fee."""
    if listings.empty:
        return pd.DataFrame()
    rows = []
    for area, g in listings.groupby("area_name"):
        hut = g[g["Brand"] == PH]
        riv = g[g["Brand"] != PH]
        if hut.empty:
            continue
        h = hut.iloc[0]
        row = {"Area": area, "Emirate": EMIRATES.get(h["emirate_code"], h["emirate_code"]),
               "Hut rank": h["rank_position"], "Listed": h["total_listed"], "Hut rating": h["rating"],
               "Hut fee": h["delivery_fee"], "Hut minimum": h["minimum_order"], "Hut ETA (min)": h["delivery_minutes"],
               "Rivals listed": riv["Brand"].nunique(),
               "Rivals ranked above Hut": int((riv["rank_position"] < h["rank_position"]).sum()),
               "Rival median fee": riv["delivery_fee"].median(), "Rival median minimum": riv["minimum_order"].median(),
               "Rival median ETA": riv["delivery_minutes"].median(), "Rival median rating": riv["rating"].median(),
               "Cheapest-fee rival": riv.sort_values("delivery_fee")["Brand"].iloc[0] if riv["delivery_fee"].notna().any() else None}
        row["Fee gap"] = _diff(row["Hut fee"], row["Rival median fee"])
        row["ETA gap"] = _diff(row["Hut ETA (min)"], row["Rival median ETA"])
        row["Rating gap"] = _diff(row["Hut rating"], row["Rival median rating"])
        row["Minimum gap"] = _diff(row["Hut minimum"], row["Rival median minimum"])
        if basket_items and basket_items.get(PH) is not None:
            hp = basket_items[PH] + (_num(h["delivery_fee"]) or 0)
            rp = []
            for r in riv.itertuples():
                if basket_items.get(r.Brand) is not None:
                    rp.append((basket_items[r.Brand] + (_num(r.delivery_fee) or 0), r.Brand))
            if rp:
                best = min(rp)
                row.update({"Hut payable": round(hp, 2), "Cheapest rival payable": round(best[0], 2),
                            "Cheapest rival (basket)": best[1], "Payable gap": round(hp - best[0], 2),
                            "Rivals cheaper": sum(1 for p, _ in rp if p < hp - 0.005)})
        row["Pressure"] = pressure_flags(row)
        rows.append(row)
    return pd.DataFrame(rows)


def _diff(a: Any, b: Any) -> Optional[float]:
    a, b = _num(a), _num(b)
    return None if a is None or b is None else round(a - b, 2)


def pressure_flags(row: dict) -> str:
    flags = []
    if (row.get("Fee gap") or 0) > 0.5:
        flags.append("fee")
    if (row.get("ETA gap") or 0) >= 10:
        flags.append("speed")
    if (row.get("Rating gap") or 0) <= -0.3:
        flags.append("rating")
    if (row.get("Rivals ranked above Hut") or 0) >= 4:
        flags.append("visibility")
    if (row.get("Payable gap") or 0) > 0.5:
        flags.append("basket")
    return ", ".join(flags) if flags else "none"


# ---------------------------------------------------------------------------
# Size and group value
# ---------------------------------------------------------------------------
_INCH = re.compile(r"(\d{1,2})\s*(?:\"|”|inch|in\b)", re.I)


def stated_inches(menu: pd.DataFrame) -> dict[str, float]:
    """Median diameter (inches) per size where platforms print one, e.g. 'Medium 10"'."""
    if menu.empty:
        return {}
    d = menu[menu["compare_key"].fillna("").str.startswith("pizza|")].copy()
    d["inch"] = d["size_label"].fillna("").map(lambda s: float(m.group(1)) if (m := _INCH.search(s)) else np.nan)
    d["size"] = d["compare_key"].str.split("|").str[2]
    s = d.dropna(subset=["inch"]).groupby("size")["inch"].median()
    return {k: float(v) for k, v in s.items()}


def size_ladder(menu: pd.DataFrame, recipe: str, diam: dict[str, float]) -> pd.DataFrame:
    """Lowest price per size for a recipe in each channel, price per square inch and size-up cost."""
    d = menu[menu["compare_key"].isin([f"pizza|{recipe}|{s}" for s in ("small", "medium", "large")]) & menu["price"].notna()]
    if d.empty:
        return pd.DataFrame()
    d = d.assign(Size=d["compare_key"].str.split("|").str[2],
                 Channel=d["Brand"] + " · " + d["platform_code"].map({"talabat": "Talabat", "direct": "Brand website"}))
    p = d.groupby(["Channel", "Brand", "Size"])["price"].min().unstack("Size")
    for s in ("small", "medium", "large"):
        if s not in p:
            p[s] = np.nan
    out = p.reset_index()
    out["Medium→Large (AED)"] = (out["large"] - out["medium"]).round(2)
    out["Large vs 2 mediums (AED)"] = (out["large"] - 2 * out["medium"]).round(2)
    out["Large vs 3 smalls (AED)"] = (out["large"] - 3 * out["small"]).round(2)
    for s in ("small", "medium", "large"):
        if diam.get(s):
            out[f"AED/sq in ({s})"] = (out[s] / (math.pi * (diam[s] / 2) ** 2)).round(3)
    return out.rename(columns={"small": "Small", "medium": "Medium", "large": "Large"})


# ---------------------------------------------------------------------------
# Offers on the market
# ---------------------------------------------------------------------------
def discount_depth(menu: pd.DataFrame) -> pd.DataFrame:
    """How much of each brand's menu is on sale, and how deep, from struck-through prices."""
    if menu.empty:
        return pd.DataFrame()
    d = menu[menu["price"].notna() & menu["original_price"].notna() & (menu["original_price"] > menu["price"])].copy()
    d["Depth"] = (1 - d["price"] / d["original_price"]) * 100
    tot = menu[menu["price"].notna()].groupby("Brand").size().rename("Items listed")
    g = d.groupby("Brand").agg(**{"Items on sale": ("price", "size"), "Median discount %": ("Depth", "median"),
                                  "Deepest discount %": ("Depth", "max"), "Avg AED saved": ("price", lambda s: 0.0)})
    g["Avg AED saved"] = d.assign(s=d["original_price"] - d["price"]).groupby("Brand")["s"].mean()
    g = g.join(tot, how="right").fillna(0)
    g["Share of menu on sale %"] = (g["Items on sale"] / g["Items listed"] * 100).round(1)
    return g.round(1).reset_index().sort_values("Deepest discount %", ascending=False)


def launch_pressure(status: pd.DataFrame, today: Optional[pd.Timestamp] = None) -> pd.DataFrame:
    """Rival offers live on each weekday, from the observed lifecycle of every offer.
    Fewer live rival offers = a quieter window to launch into."""
    if status.empty:
        return pd.DataFrame()
    s = status[status["Brand"] != PH].copy()
    if s.empty:
        return pd.DataFrame()
    s["first"] = pd.to_datetime(s["first_seen"], utc=True).dt.tz_convert("Asia/Dubai").dt.normalize()
    s["last"] = pd.to_datetime(s["last_seen"], utc=True).dt.tz_convert("Asia/Dubai").dt.normalize()
    days = pd.date_range(s["first"].min(), max(s["last"].max(), s["first"].min()), freq="D")
    live = pd.DataFrame({"day": days})
    live["Rival offers live"] = [int(((s["first"] <= d) & (s["last"] >= d)).sum()) for d in days]
    live["Weekday"] = live["day"].dt.day_name()
    return live


def gap_streaks(hist: pd.DataFrame, key: str) -> pd.DataFrame:
    """Daily lowest price for Hut vs cheapest rival on one item, and whether Hut was above."""
    h = hist[hist["compare_key"] == key].copy()
    if h.empty or PH not in set(h["Brand"]):
        return pd.DataFrame()
    h["observed_at"] = pd.to_datetime(h["observed_at"], utc=True)
    h["day"] = h["observed_at"].dt.tz_convert("Asia/Dubai").dt.normalize().dt.tz_localize(None)
    daily = h.groupby(["day", "Brand"])["price"].min().unstack("Brand").sort_index()
    daily = daily.reindex(pd.date_range(daily.index.min(), pd.Timestamp.now(tz="Asia/Dubai").tz_localize(None).normalize())).ffill()
    rivals = [c for c in daily.columns if c != PH]
    if not rivals:
        return pd.DataFrame()
    out = pd.DataFrame({"day": daily.index, "Pizza Hut": daily[PH].values,
                        "Cheapest rival": daily[rivals].min(axis=1).values,
                        "Cheapest rival brand": daily[rivals].idxmin(axis=1).values})
    out["Gap"] = (out["Pizza Hut"] - out["Cheapest rival"]).round(2)
    out["Hut above"] = out["Gap"] > 0.005
    out["Streak"] = out["Hut above"].groupby((out["Hut above"] != out["Hut above"].shift()).cumsum()).cumcount() + 1
    out.loc[~out["Hut above"], "Streak"] = 0
    return out


# ---------------------------------------------------------------------------
# Finance: pilot economics. Every field is an assumption the user owns.
# ---------------------------------------------------------------------------
@dataclass
class Pilot:
    aov: float = 80.0                 # basket items value, AED (default comes from the checkout tool)
    cogs_pct: float = 30.0            # food + packaging cost, % of items
    commission_pct: float = 20.0      # aggregator commission, % of items (set to your contract)
    delivery_cost: float = 6.0        # courier / delivery cost Hut bears per order
    credit: float = 5.0               # AED credit per redeemed order
    partner_pct: float = 0.0          # % of the credit reimbursed by a partner / aggregator
    weekly_orders: float = 500.0      # baseline weekly orders in scope
    uplift_pct: float = 10.0          # extra orders the offer brings, % of baseline
    upside_uplift_pct: float = 25.0
    redeem_pct: float = 100.0         # share of orders that use the credit
    weeks: float = 4.0
    hurdle: float = 10.0              # minimum contribution per credited order, AED
    reimb_days: float = 30.0          # days until a partner repays its share


def unit_contribution(p: Pilot) -> float:
    return p.aov * (1 - p.cogs_pct / 100 - p.commission_pct / 100) - p.delivery_cost


def net_credit(p: Pilot) -> float:
    return p.credit * (1 - p.partner_pct / 100)


def pilot_result(p: Pilot) -> dict[str, float]:
    cm = unit_contribution(p)
    cn = net_credit(p)
    r = p.redeem_pct / 100
    u = p.uplift_pct / 100
    b = p.weekly_orders
    inc = b * u
    credited = b * (1 + u) * r
    net_week = inc * cm - credited * cn
    denom = cm - r * cn
    be_uplift = (r * cn / denom * 100) if denom > 0 else float("inf")
    return {"contribution_per_order": cm, "contribution_after_credit": cm - cn, "incremental_orders_week": inc,
            "credited_orders_week": credited, "credit_cost_week": credited * cn, "net_week": net_week,
            "net_pilot": net_week * p.weeks, "breakeven_uplift_pct": be_uplift,
            "breakeven_orders_week": b * be_uplift / 100 if math.isfinite(be_uplift) else float("inf"),
            "affordable_credit": max(cm - p.hurdle, 0) / (1 - p.partner_pct / 100) if p.partner_pct < 100 else float("inf"),
            "cash_bridge": credited * p.credit * (p.partner_pct / 100) * p.reimb_days / 7}


def upside_probability(p: Pilot) -> Optional[float]:
    """Chance the upside case must occur (rest = base case) for the pilot to break even."""
    base = pilot_result(p)["net_pilot"]
    up = pilot_result(replace(p, uplift_pct=p.upside_uplift_pct))["net_pilot"]
    if base >= 0:
        return 0.0
    if up <= 0:
        return None
    return -base / (up - base)


def sensitivity(p: Pilot, credits: list[float], uplifts: list[float]) -> pd.DataFrame:
    rows = [{"Credit (AED)": c, **{f"{u:g}% uplift": round(pilot_result(replace(p, credit=c, uplift_pct=u))["net_pilot"])
                                   for u in uplifts}} for c in credits]
    return pd.DataFrame(rows)


def price_rise_to_protect(p: Pilot, hut_price: Optional[float], rival_price: Optional[float]) -> dict[str, Any]:
    """Item price rise that restores the contribution hurdle after the credit, vs headroom before the rival listing."""
    keep = 1 - p.commission_pct / 100 - p.cogs_pct / 100
    shortfall = max(p.hurdle - (unit_contribution(p) - net_credit(p)), 0)
    rise = shortfall / keep if keep > 0 else float("inf")
    head = None if hut_price is None or rival_price is None else rival_price - hut_price
    return {"shortfall": shortfall, "rise": rise, "rise_pct": rise / p.aov * 100 if p.aov else 0.0,
            "headroom": head, "fits": None if head is None else rise <= head}


def targeted_vs_blanket(p: Pilot, target_share: float, target_uplift: float) -> pd.DataFrame:
    """Hold price vs blanket credit vs credit sent to a target share of customers."""
    blanket = pilot_result(p)["net_pilot"]
    t = pilot_result(replace(p, weekly_orders=p.weekly_orders * target_share, uplift_pct=target_uplift))["net_pilot"]
    return pd.DataFrame([{"Plan": "Hold price", "Net pilot contribution (AED)": 0.0},
                         {"Plan": "Blanket credit", "Net pilot contribution (AED)": round(blanket, 2)},
                         {"Plan": f"Targeted credit ({target_share * 100:.0f}% of orders)",
                          "Net pilot contribution (AED)": round(t, 2)}])


def voucher_invitations(reserve: float, p: Pilot, redemption_pct: float) -> float:
    per = net_credit(p) * redemption_pct / 100
    return reserve / per if per > 0 else float("inf")
