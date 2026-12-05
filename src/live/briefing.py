"""Morning briefing: what changed in the market since yesterday.

    python -m src.live.briefing --preview out.html     # render only
    python -m src.live.briefing --send                 # email subscribers (once per Dubai day, from 06:00)

Sending uses any SMTP account configured through environment variables (a free
Gmail account with an app password works): SMTP_HOST, SMTP_PORT, SMTP_USER,
SMTP_PASSWORD, optional BRIEFING_FROM and APP_URL (dashboard link + unsubscribe).
Without them the briefing is still built and shown on the dashboard's Briefing page.
"""
from __future__ import annotations

import argparse
import html
import os
import smtplib
import sys
from datetime import datetime, timezone
from email.message import EmailMessage
from typing import Any

import pandas as pd

from src.live import store
from src.live.analysis import is_minor_offer, summarize_moves, COMPETITORS, PH, comparison, label, promotion_status, sources_age_hours

WINDOW_DAYS = 26 / 24   # "since yesterday's briefing", with slack for scheduling delays


def _aed(v: Any) -> str:
    try:
        return f"AED {float(v):,.2f}".replace(".00", "")
    except (TypeError, ValueError):
        return "—"


def _top_findings(n: int = 5):
    try:
        from src.live.findings import collect_checks
        return [c for c in collect_checks() if not c.passed][:n]
    except Exception:  # the briefing must still go out if the audit cannot run
        return []


def build() -> dict[str, Any]:
    menu = label(pd.DataFrame(store.get_latest_menu()))
    table = comparison(menu, brands=[PH, *COMPETITORS]) if not menu.empty else pd.DataFrame()
    gap = table.dropna(subset=["Gap (%)"]) if "Gap (%)" in table else pd.DataFrame()
    pizzas = gap[gap["compare_key"].str.startswith("pizza|")] if not gap.empty else gap

    changes = label(pd.DataFrame(store.get_price_changes(days=WINDOW_DAYS)))
    menu_changes = label(pd.DataFrame(store.get_menu_changes(days=WINDOW_DAYS)))
    # The Pizza Hut team already knows its own changes; the briefing is about everyone else.
    changes = changes[changes["Brand"] != PH] if not changes.empty else changes
    menu_changes = menu_changes[menu_changes["Brand"] != PH] if not menu_changes.empty else menu_changes
    promos = promotion_status()
    new_offers = promos[(promos["status"] == "New") & (promos["Brand"] != PH) & ~promos["title"].map(is_minor_offer)] \
        if not promos.empty else promos
    ended = promos[(promos["status"] == "Ended") &
                   (promos["Brand"] != PH) & ~promos["title"].map(is_minor_offer) &
                   (pd.to_datetime(promos["ended_at"], utc=True) > pd.Timestamp.now(tz="UTC") - pd.Timedelta(hours=30))] \
        if not promos.empty else promos

    listings = label(pd.DataFrame(store.get_latest_listings()))
    coverage = []
    if not listings.empty:
        for area, grp in listings.groupby("area_name", sort=False):
            ph = grp[grp["Brand"] == PH]
            rivals = grp[grp["Brand"].isin(COMPETITORS)]
            best = rivals.sort_values("rank_position").iloc[0] if not rivals.empty else None
            coverage.append({
                "area": area,
                "ph_rank": int(ph["rank_position"].iloc[0]) if not ph.empty else None,
                "ph_status": ph["open_status"].iloc[0] if not ph.empty else "Not listed",
                "ph_eta": ph["delivery_minutes"].iloc[0] if not ph.empty else None,
                "ph_fee": ph["delivery_fee"].iloc[0] if not ph.empty else None,
                "best_rival": f"{best['Brand']} (#{int(best['rank_position'])})" if best is not None else "—",
            })
    src = pd.DataFrame(store.get_sources_status())
    stale = []
    if not src.empty:
        worked = src[src["last_success_at"].notna()]
        stale = [f"{store.BRANDS.get(r.brand_code, r.brand_code)} · {r.platform_code} · {r.area_name}"
                 for r in worked.itertuples() if (sources_age_hours(r.last_success_at) or 0) > 30]

    return {
        "date": datetime.now(timezone.utc).astimezone(store.UAE_TZ).strftime("%A %d %B %Y"),
        "position": float(pizzas["Gap (%)"].median()) if not pizzas.empty else None,
        "index": float(pizzas["Index"].median()) if not pizzas.empty and "Index" in pizzas else None,
        "cheapest": int((pizzas["Gap (AED)"] <= 0).sum()) if not pizzas.empty else 0,
        "matched": len(pizzas),
        "premiums": pizzas.sort_values("Gap (%)", ascending=False).head(3)[["Item", "Gap (%)", "Cheapest rival"]]
        .to_dict("records") if not pizzas.empty else [],
        "price_moves": changes.to_dict("records") if not changes.empty else [],
        "move_summary": summarize_moves(changes).to_dict("records") if not changes.empty else [],
        "new_offers": new_offers.to_dict("records") if not new_offers.empty else [],
        "ended_offers": ended.to_dict("records") if not ended.empty else [],
        "menu_added": menu_changes[menu_changes["change"] == "added"].to_dict("records") if not menu_changes.empty else [],
        "menu_removed": menu_changes[menu_changes["change"] == "removed"].to_dict("records") if not menu_changes.empty else [],
        "coverage": coverage,
        "stale": stale,
        "findings": [{"title": c.title, "owner": c.owner, "severity": c.severity, "summary": c.summary}
                     for c in _top_findings()],
    }


# ---------------------------------------------------------------------------
# Rendering (table layout + inline styles so it renders in Outlook and Gmail)
# ---------------------------------------------------------------------------
def _e(v: Any) -> str:
    return html.escape("" if v is None else str(v))


def _section(title: str, rows_html: str, empty: str) -> str:
    body = rows_html or f'<tr><td style="padding:8px 0;color:#78716C;font-size:14px">{_e(empty)}</td></tr>'
    return (f'<tr><td style="padding:22px 28px 4px 28px;font-family:Georgia,serif;font-size:19px;color:#1C1917;'
            f'font-weight:bold">{_e(title)}</td></tr><tr><td style="padding:0 28px"><table width="100%" '
            f'cellpadding="0" cellspacing="0">{body}</table></td></tr>')


def _row(left: str, right: str = "", note: str = "") -> str:
    return (f'<tr><td style="padding:8px 0;border-bottom:1px solid #F1EBE2;font-size:14px;color:#1C1917">{left}'
            + (f'<div style="font-size:12px;color:#78716C">{note}</div>' if note else "")
            + f'</td><td style="padding:8px 0;border-bottom:1px solid #F1EBE2;font-size:14px;text-align:right;'
              f'font-weight:bold;color:#1C1917;white-space:nowrap">{right}</td></tr>')


def render_html(b: dict[str, Any], app_url: str = "", unsubscribe_url: str = "") -> str:
    pos = f"{b['position']:+.0f}%" if b["position"] is not None else "—"
    idx = f"{b['index']:.0f}" if b["index"] is not None else "—"
    kpi = (f'<table width="100%" cellpadding="0" cellspacing="0"><tr>'
           + "".join(f'<td style="padding:14px;background:#FFFFFF;border-radius:12px;width:33%">'
                     f'<div style="font-size:11px;letter-spacing:1.5px;color:#78716C;text-transform:uppercase">{_e(l)}</div>'
                     f'<div style="font-family:Georgia,serif;font-size:26px;font-weight:bold;color:{c}">{_e(v)}</div>'
                     f'<div style="font-size:12px;color:#78716C">{_e(n)}</div></td><td width="10"></td>'
                     for l, v, c, n in [
                         ("Rival items repriced", str(sum(m["items"] for m in b.get("move_summary", []))), "#C8102E" if b["price_moves"] else "#1C1917",
                          "since yesterday"),
                         ("New rival offers", str(len(b["new_offers"])), "#C8102E" if b["new_offers"] else "#1C1917",
                          f"{len(b['ended_offers'])} ended"),
                         ("Pizza Hut vs cheapest rival", pos, "#C8102E" if (b["position"] or 0) > 0 else "#15803D",
                          f"Cheapest on {b['cheapest']} / {b['matched']} pizzas")])
           + "</tr></table>")
    summary = "".join(_row(f"{_e(m['Brand'])} · {_e(m['Platform'])}", f"{m['median_pct']:+.0f}%", _e(m["headline"]))
                      for m in b.get("move_summary", [])[:8])
    moves = summary + "".join(_row(f"{_e(m['Brand'])} · {_e(m['item_name'])} {_e(m.get('size_label') or '')}",
                         f"{_aed(m['previous_price'])} → {_aed(m['current_price'])}", _e(f"{m['Platform']} · {m['area_name']}"))
                    for m in [x for x in b["price_moves"] if not is_minor_offer(x["item_name"])][:(4 if summary else 15)])
    offers = "".join(_row(f"{_e(o['Brand'])} · {_e(o['title'])}", _aed(o["price"]) if pd.notna(o.get("price")) else "",
                          _e(o["Platform"])) for o in b["new_offers"][:15])
    ended = "".join(_row(f"{_e(o['Brand'])} · {_e(o['title'])}", "Ended", _e(f"ran {o['running_days']} days"))
                    for o in b["ended_offers"][:10])
    launches = "".join(_row(f"{_e(m['Brand'])} · {_e(m['item_name'])}", _aed(m["price"]),
                            _e(f"New on {m['Platform']} · {m['area_name']}")) for m in b["menu_added"][:12])
    launches += "".join(_row(f"{_e(m['Brand'])} · {_e(m['item_name'])}", "Removed", _e(f"{m['Platform']} · {m['area_name']}"))
                        for m in b["menu_removed"][:8])
    cov = "".join(_row(_e(c["area"]),
                       (f"#{c['ph_rank']}" if c["ph_rank"] else "Not listed"),
                       _e(f"{c['ph_status'] or ''}{' · ' + str(int(c['ph_eta'])) + ' min' if c['ph_eta'] and pd.notna(c['ph_eta']) else ''}"
                          f" · best rival {c['best_rival']}"))
                  for c in b["coverage"])
    premiums = "".join(_row(_e(p["Item"]), f"{p['Gap (%)']:+.0f}%", _e(f"vs {p['Cheapest rival']}")) for p in b["premiums"])
    link = (f'<a href="{_e(app_url)}" style="display:inline-block;background:#C8102E;color:#fff;text-decoration:none;'
            f'padding:10px 20px;border-radius:999px;font-weight:bold;font-size:14px">Open the dashboard</a>') if app_url else ""
    foot = (f'<a href="{_e(unsubscribe_url)}" style="color:#78716C">Unsubscribe</a>' if unsubscribe_url else "")
    return f"""<!doctype html><html><body style="margin:0;background:#FBF7F1;font-family:Arial,Helvetica,sans-serif">
<table width="100%" cellpadding="0" cellspacing="0" style="background:#FBF7F1"><tr><td align="center" style="padding:24px 12px">
<table width="640" cellpadding="0" cellspacing="0" style="max-width:640px;background:#FBF7F1">
<tr><td style="background:#C8102E;border-radius:18px;padding:28px">
<div style="font-size:11px;letter-spacing:2px;color:#FFD7DC;text-transform:uppercase">Pizza Hut UAE · Morning briefing</div>
<div style="font-family:Georgia,serif;font-size:28px;color:#FFF8F0;font-weight:bold;margin-top:6px">{_e(b['date'])}</div>
<div style="height:16px"></div>{kpi}</td></tr>
{_section("What needs attention", "".join(_row(f"<b>{_e(f['title'])}</b>", _e(f['severity'].upper()), _e(f"{f['owner']} · {f['summary']}")) for f in b.get("findings", [])), "Nothing needs attention today.")}
{_section("Rival price moves since yesterday", moves, "No price changes across the tracked brands.")}
{_section("New rival offers", offers, "No new offers launched.")}
{_section("Rival offers that ended", ended, "No offers ended.")}
{_section("Rival menu launches & removals", launches, "No menu items added or removed.")}
{_section("Biggest Pizza Hut premiums", premiums, "No matched items.")}
{_section("Pizza Hut on Talabat across the UAE", cov, "Area scan not available yet.")}
{_section("Data health", "".join(_row(_e(s), "Stale") for s in b["stale"]), "All sources refreshed in the last 30 hours.")}
<tr><td style="padding:26px 28px">{link}</td></tr>
<tr><td style="padding:0 28px 30px 28px;font-size:12px;color:#78716C">Prices, fees and offers collected automatically from
brand websites and Talabat. {foot}</td></tr>
</table></td></tr></table></body></html>"""


def render_text(b: dict[str, Any]) -> str:
    lines = [f"Pizza Hut UAE — Morning briefing, {b['date']}", ""]
    if b["position"] is not None:
        lines.append(f"Price position {b['position']:+.0f}% vs cheapest rival; cheapest on {b['cheapest']}/{b['matched']}.")
    lines.append(f"Rivals: {len(b['price_moves'])} price moves, {len(b['new_offers'])} new offers, "
                 f"{len(b['ended_offers'])} ended, {len(b['menu_added'])} menu launches.")
    return "\n".join(lines)


def send(force: bool = False) -> int:
    now = datetime.now(timezone.utc).astimezone(store.UAE_TZ)
    day = now.date().isoformat()
    if not force and (now.hour < 6 or store.briefing_sent_on(day)):
        print(f"Briefing not due (Dubai {now:%H:%M}; already sent today: {store.briefing_sent_on(day)}).")
        return 0
    host, user, password = os.environ.get("SMTP_HOST"), os.environ.get("SMTP_USER"), os.environ.get("SMTP_PASSWORD")
    subs = store.active_subscribers()
    if not subs:
        print("No subscribers yet.")
        return 0
    if not (host and user and password):
        print("Email sending is not configured (SMTP_HOST / SMTP_USER / SMTP_PASSWORD). Briefing not sent.")
        return 0
    b = build()
    app_url = os.environ.get("APP_URL", "").rstrip("/")
    sender = os.environ.get("BRIEFING_FROM") or user
    sent = 0
    with smtplib.SMTP(host, int(os.environ.get("SMTP_PORT") or 587), timeout=60) as smtp:
        smtp.starttls()
        smtp.login(user, password)
        for s in subs:
            msg = EmailMessage()
            msg["Subject"] = f"Pizza Hut UAE · Morning briefing · {b['date']}"
            msg["From"] = sender
            msg["To"] = s["email"]
            unsub = f"{app_url}/?unsubscribe={s['token']}" if app_url else ""
            if unsub:
                msg["List-Unsubscribe"] = f"<{unsub}>"
            msg.set_content(render_text(b) + (f"\n\nUnsubscribe: {unsub}" if unsub else ""))
            msg.add_alternative(render_html(b, app_url, unsub), subtype="html")
            try:
                smtp.send_message(msg)
                sent += 1
            except smtplib.SMTPException as exc:
                print(f"Could not send to one recipient ({type(exc).__name__}).", file=sys.stderr)
    store.mark_briefing_sent(day, sent)
    print(f"Briefing sent to {sent} subscriber(s).")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--send", action="store_true")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--preview")
    args = parser.parse_args(argv)
    store.ensure_live_schema()
    if args.preview:
        with open(args.preview, "w", encoding="utf-8") as fh:
            fh.write(render_html(build(), os.environ.get("APP_URL", "")))
        print(f"Preview written to {args.preview}")
    if args.send:
        return send(force=args.force)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
