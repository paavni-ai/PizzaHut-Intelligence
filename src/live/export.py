"""Exports for other teams' tools: daily CSV tables for Power BI / Excel and an offers calendar for Outlook."""
from __future__ import annotations

import argparse
import hashlib
import io
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from src.live import store
from src.live.analysis import is_minor_offer, label, promotion_status

COLUMNS = {
    "prices.csv": ["Brand", "Platform", "area_name", "item_name", "size_label", "crust", "price", "original_price", "kind",
                   "compare_key", "is_available", "observed_at", "run_id"],
    "fees.csv": ["Brand", "Platform", "area_name", "delivery_fee", "service_fee", "small_order_fee", "small_order_threshold",
                 "minimum_order", "delivery_eta", "observed_at", "run_id"],
    "area_listings.csv": ["Brand", "area_name", "emirate_code", "rank_position", "total_listed", "rating", "ratings_count",
                          "delivery_fee", "minimum_order", "delivery_minutes", "open_status", "observed_at", "run_id"],
    "offers.csv": ["Brand", "Platform", "area_name", "title", "price", "discount_pct", "promo_code", "valid_until", "observed_at", "run_id"],
}


def frames() -> dict[str, pd.DataFrame]:
    sources = {
        "prices.csv": label(pd.DataFrame(store.get_latest_menu())),
        "fees.csv": label(pd.DataFrame(store.get_latest_fees())),
        "area_listings.csv": label(pd.DataFrame(store.get_latest_listings())),
        "offers.csv": label(pd.DataFrame(store.get_latest_promotions())),
    }
    out = {}
    for name, df in sources.items():
        cols = [c for c in COLUMNS[name] if c in df.columns]
        out[name] = df[cols] if not df.empty else pd.DataFrame(columns=COLUMNS[name])
    return out


def csv_zip(data: dict[str, pd.DataFrame]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, df in data.items():
            z.writestr(name, df.to_csv(index=False))
        z.writestr("README.txt", "Pizza Hut UAE market intelligence. Latest collection per source; every row has the run_id of the "
                                 "collection that holds its raw evidence. Prices are AED as displayed to customers.\n")
    return buf.getvalue()


def _esc(t: str) -> str:
    return str(t).replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _fold(line: str) -> str:
    out, cur = [], line
    while len(cur.encode()) > 73:
        out.append(cur[:73]); cur = " " + cur[73:]
    return "\r\n".join(out + [cur])


def build_ics(status: pd.DataFrame, now: datetime | None = None) -> str:
    """One all-day event per rival offer, from first sighting to last sighting (or today if still running)."""
    now = now or datetime.now(timezone.utc)
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Pizza Hut UAE market intelligence//rival offers//EN",
             "CALSCALE:GREGORIAN", "X-WR-CALNAME:Rival offers (UAE pizza)"]
    if not status.empty:
        s = status[(status["Brand"] != "Pizza Hut") & ~status["title"].map(is_minor_offer)]
        for r in s.itertuples():
            first = pd.to_datetime(r.first_seen, utc=True).tz_convert("Asia/Dubai").date()
            last = pd.to_datetime(r.last_seen, utc=True).tz_convert("Asia/Dubai").date()
            running = r.status != "Ended"
            end = max(last, now.astimezone(timezone(timedelta(hours=4))).date()) if running else last
            uid = hashlib.sha1(f"{r.Brand}|{r.Platform}|{r.title}|{first}".encode()).hexdigest()[:20] + "@pizzahut-intel"
            lines += ["BEGIN:VEVENT", f"UID:{uid}", f"DTSTAMP:{now.strftime('%Y%m%dT%H%M%SZ')}",
                      f"DTSTART;VALUE=DATE:{first.strftime('%Y%m%d')}", f"DTEND;VALUE=DATE:{(end + timedelta(days=1)).strftime('%Y%m%d')}",
                      _fold(f"SUMMARY:{_esc(r.Brand)}: {_esc(str(r.title)[:80])}"),
                      _fold(f"DESCRIPTION:{_esc(r.Platform)} · {'still running' if running else 'ended'} · first seen {first}"),
                      "END:VEVENT"]
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Write the CSV tables and the rival-offer calendar to a folder.")
    ap.add_argument("--out", default="export")
    a = ap.parse_args(argv)
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    for name, df in frames().items():
        df.to_csv(out / name, index=False)
    (out / "rival_offers.ics").write_text(build_ics(promotion_status()), encoding="utf-8", newline="")
    print(f"Wrote {len(COLUMNS)} CSV files and rival_offers.ics to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
