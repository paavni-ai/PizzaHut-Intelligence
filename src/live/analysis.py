"""Shared analysis used by the dashboard and the morning briefing (no Streamlit imports)."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Optional

import pandas as pd

from src.live import store
from src.live.matching import describe_key

PH = "Pizza Hut"
COMPETITORS = ["Domino's", "Papa John's", "Freedom Pizza"]
OTHER_CHAINS = ["Little Caesars", "Dodo Pizza", "800 Pizza", "Maestro Pizza", "Papa Murphy's"]
ALL_BRANDS = [PH, *COMPETITORS, *OTHER_CHAINS]
PLATFORM_LABELS = {"talabat": "Talabat", "direct": "Brand website"}
SIZE_ORDER = {"personal": -1, "small": 0, "medium": 1, "large": 2, "xlarge": 3}


def label(df: pd.DataFrame) -> pd.DataFrame:
    if not df.empty:
        if "brand_code" in df:
            df["Brand"] = df["brand_code"].map(store.BRANDS).fillna(df["brand_code"])
        if "platform_code" in df:
            df["Platform"] = df["platform_code"].map(PLATFORM_LABELS).fillna(df["platform_code"].map(store.PLATFORMS))
    return df


def channel_name(brand: str, platform: str) -> str:
    return f"{brand} · {PLATFORM_LABELS.get(platform, platform)}"


CHANNEL_ORDER = [channel_name(b, p) for b in ALL_BRANDS for p in ("direct", "talabat")]


def comparison(menu: pd.DataFrame, channels: Optional[list[str]] = None,
               brands: Optional[list[str]] = None) -> pd.DataFrame:
    """One row per matched item; one column per brand x platform with the lowest price charged there today.
    The gap is Pizza Hut's lowest available price vs the cheapest competitor channel."""
    if menu.empty:
        return pd.DataFrame()
    df = menu[menu["compare_key"].notna() & menu["price"].notna()]
    if brands is not None:
        df = df[df["Brand"].isin(brands)]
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
        # Price index: Pizza Hut vs the average of the competitor channels (market = 100).
        out["Index"] = (out["Pizza Hut"] / out[rival_cols].mean(axis=1) * 100).round(0)
    return out


def price_index_history(days: int = 90) -> pd.DataFrame:
    """Daily Pizza Hut price index vs the average competitor price for matched pizzas (market = 100)."""
    hist = label(pd.DataFrame(store.get_price_history(days=days)))
    if hist.empty:
        return pd.DataFrame()
    hist = hist[hist["compare_key"].str.startswith("pizza|") & hist["Brand"].isin([PH, *COMPETITORS])]
    if hist.empty:
        return pd.DataFrame()
    hist["observed_at"] = pd.to_datetime(hist["observed_at"], utc=True)
    hist["day"] = hist["observed_at"].dt.tz_convert("Asia/Dubai").dt.date
    # Step series: each source/key price holds until its next stored version, so carry
    # forward per (brand, platform, area, key) across days.
    days_all = pd.date_range(hist["day"].min(), datetime.now(timezone.utc).astimezone(store.UAE_TZ).date())
    last = (hist.sort_values("observed_at")
            .groupby(["Brand", "platform_code", "area_name", "compare_key", "day"])["price"].min().reset_index())
    frames = []
    for key, grp in last.groupby(["Brand", "platform_code", "area_name", "compare_key"]):
        s = grp.set_index(pd.to_datetime(grp["day"]))["price"].reindex(days_all).ffill()
        frames.append(pd.DataFrame({"day": days_all, "price": s.values, "Brand": key[0], "compare_key": key[3]}))
    daily = pd.concat(frames).dropna()
    per = daily.groupby(["day", "compare_key", "Brand"])["price"].min().unstack("Brand")
    if PH not in per.columns:
        return pd.DataFrame()
    rivals = [c for c in COMPETITORS if c in per.columns]
    per = per.dropna(subset=[PH])
    per = per[per[rivals].notna().any(axis=1)]
    per["index"] = per[PH] / per[rivals].mean(axis=1) * 100
    out = per.groupby(level="day")["index"].median().reset_index()
    out.columns = ["day", "index"]
    return out


def promotion_status(days: int = 60) -> pd.DataFrame:
    """Offer lifecycle per brand/platform: New today, Running (N days), Ended."""
    t = label(pd.DataFrame(store.get_promotion_timeline(days)))
    if t.empty:
        return t
    t["title"] = t["title"].str.replace(r":\s*AED.*$", "", regex=True).str.strip()
    t = (t.groupby(["Brand", "Platform", "title"], as_index=False)
         .agg(first_seen=("first_seen", "min"), last_seen=("last_seen", "max"),
              source_latest=("source_latest", "max"), source_first=("source_first", "min"),
              price=("price", "max")))
    now = datetime.now(timezone.utc)
    first = pd.to_datetime(t["first_seen"], utc=True)
    last = pd.to_datetime(t["last_seen"], utc=True)
    latest = pd.to_datetime(t["source_latest"], utc=True)
    t["running_days"] = ((last - first).dt.total_seconds() / 86400).round().astype(int) + 1
    ended = last < latest - pd.Timedelta(minutes=5)
    t["status"] = "Running"
    tracked_from = pd.to_datetime(t["source_first"], utc=True)
    # "New" only if it appeared after we were already tracking the source (not on its first day).
    t.loc[((now - first) < pd.Timedelta(hours=26)) & (first > tracked_from + pd.Timedelta(hours=1)), "status"] = "New"
    t.loc[ended, "status"] = "Ended"
    t["ended_at"] = last.where(ended)
    return t


def sources_age_hours(ts: Any) -> Optional[float]:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(str(ts))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - dt).total_seconds() / 3600


def summarize_moves(moves: pd.DataFrame) -> pd.DataFrame:
    """Collapse item-level price changes into one line per brand x platform x direction.

    Most large moves are a platform discount starting (prices fall by a round %) or ending (prices
    return to regular), so the lines say that instead of listing every item and size."""
    cols = ["Brand", "Platform", "direction", "items", "median_pct", "headline"]
    if moves.empty:
        return pd.DataFrame(columns=cols)
    m = moves.copy()
    m["pct"] = (m["current_price"] / m["previous_price"] - 1) * 100
    m["direction"] = m["pct"].map(lambda v: "cut" if v < 0 else "rise")
    m["item_key"] = m["item_name"].fillna("") + "|" + m["size_label"].fillna("")
    out = []
    for (brand, plat, d), g in m.groupby(["Brand", "Platform", "direction"]):
        n = g["item_key"].nunique()
        med = float(g["pct"].median())
        if d == "cut":
            head = (f"{n} items cut about {abs(med):.0f}% — looks like a {PLATFORM_LABELS.get(g['platform_code'].iloc[0], plat)} "
                    "discount starting" if n >= 5 and abs(med) >= 10 else f"{n} item(s) cut {abs(med):.0f}%")
        else:
            head = (f"{n} items up about {med:.0f}% — looks like a discount ending, prices back to regular"
                    if n >= 5 and med >= 10 else f"{n} item(s) up {med:.0f}%")
        out.append({"Brand": brand, "Platform": plat, "direction": d, "items": n, "median_pct": med, "headline": head})
    return pd.DataFrame(out, columns=cols).sort_values("items", ascending=False).reset_index(drop=True)


_MINOR = re.compile(r"\b(water|sauce|dip|ketchup|sachet|packet|pepsi|cola|7\s*up|mirinda|soft drink|juice|can|cup|bottle|"
                    r"cutlery|napkin|seasoning|dressing|mayo)\b", re.I)


def is_minor_offer(title: str) -> bool:
    """Single drinks, sauces and sachets: a platform discount on these is not a campaign."""
    return bool(_MINOR.search(title or ""))
