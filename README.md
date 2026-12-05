# Pizza Hut UAE — Live Competitor Prices

A Streamlit dashboard comparing Pizza Hut UAE with Domino's, Papa John's and
Freedom Pizza: menus, prices, promotions, delivery fees and minimum orders.
It covers the brands' own ordering sites and the delivery apps.

**Every number is collected automatically from the live platforms.** Nothing is
typed in or seeded by hand. If a platform can't be read, the dashboard says so
and shows the exact reason.

## How it works

```
GitHub Actions (09:00 + 21:00 Dubai) ─► python -m src.live.run ─► Neon Postgres ─► Streamlit app
```

- **Collectors.** Each source has its own collector in `src/live/collectors/`.
  - They check the same customer delivery areas for every brand: Dubai Marina
    and Downtown Dubai.
  - Every attempt is stored in `live_runs`, including the ones that were
    blocked or failed. Each record carries its HTTP status and error, plus a
    gzipped copy of the raw response with its SHA-256, kept for 45 days.
- **What each run stores:**
  - every item and price → `live_menu_prices`
  - fees → `live_fees`
  - promotions → `live_promotions`
- **Dashboard views.** The dashboard always shows each source's latest
  successful run. History is kept, so trends and price changes build up run by
  run.
- **Cross-brand matching** (`src/live/matching.py`) is deterministic. It pairs
  items only when the recipe and size are both recognisable, for example
  `pizza|pepperoni|large`.
  - Premium variants (e.g. "Hot Honey Pepperoni"), meal boxes and items whose
    size isn't stated are never force-paired.
  - They still appear in the full menus.

## Findings, evidence and exports

- **Findings** (landing page): an automated audit of how Pizza Hut appears on Talabat against rivals. Each finding has an owner, a suggested next step, the rows that prove it, and links to the saved collection runs (`src/live/findings.py`). Checks with nothing to report are listed too.
- **Evidence locker**: every run with its raw response and SHA-256 fingerprint; download or verify.
- **Bundle value**: multi-pizza offers compared in AED per pizza, read from the offer text (`src/live/bundles.py`). Unreadable offers are listed, never guessed.
- **Data and calendar**: CSV tables for Power BI/Excel and an `.ics` calendar of rival offers for Outlook. `python -m src.live.export --out export` writes the same files.
- **How numbers are made**: methods, thresholds and what the tool cannot see.

## Decision tools

Built on the collected data (`src/live/decisions.py`, pages in `src/live/decision_ui.py`):

- **Decision desk**: pick a question, open the tool that answers it.
- **Basket checkout**: what a shopper pays per channel after delivery, service and small-order fees; gap split into items vs fees; levers that close it.
- **Area map**: 17 scanned areas on price, fees, speed, rating and visibility.
- **Offer designer**: credit needed to reach a target share of scenarios, offer what-ifs, blanket vs local cost, size-up value, rival discount depth.
- **Offers & price moves**: rival offer calendar, quietest launch day, how long price gaps persist.
- **Pilot economics**: contribution, break-even uplift, affordable credit, cash bridge, sensitivity. Cost and uptake inputs are the user's own assumptions, not collected data.

Every tool writes its inputs to the page URL, so a copied link reproduces the view.

## Sources (verified 30 Nov 2026)

| Brand | Platform | Source | What is collected |
|---|---|---|---|
| Domino's | Brand site | dominos.ae ordering API (`order.golo03.dominos.com`) | Store for each area, every product/size/crust price, live coupons, delivery fee (AED 8.50), minimum order |
| Papa John's | Brand site | `order.papajohns.ae` API | Outlet by delivery zone, full menu (one row per size), deals, minimum order (AED 30); delivery fee read from papajohns.ae/faq |
| Freedom Pizza | Brand site | Locale / Ordering.co API | Full menu by size, combos, offer prices, delivery fee, service fee, minimum order, delivery zone |
| All four | Talabat | Area listing + branch menu pages | Serving branch, delivery fee, minimum order, ETA, full menu with discounted ("was") prices, offers |
| Pizza Hut | Brand site | `uae.pizzahut.me` | **Blocked**: HTTP 403 to every non-UAE IP. Probed each run and logged. |
| All four | Deliveroo, Careem, Noon | — | **Blocked**: Cloudflare/Akamai bot protection. Probed each run and logged. |

Pizza Hut's live prices therefore come from **Talabat**.

The old `pizzahut-me.com` catalog is no longer used. It dates from 2015 and
its prices are about a third below the real ones.

### Known limits

- **Talabat sizes and crusts.** For items with a size/crust pop-up, Talabat
  shows only the starting price. Those rows are labelled
  "Base option (size chosen at checkout)" and are not size-matched.
- **Talabat service fee.** Talabat adds its service fee at checkout, and it
  isn't on public pages.
- **Bot protection.** Cloudflare sometimes refuses individual Talabat requests.
  Those runs are recorded as `blocked`, and the dashboard flags any source
  older than 30 hours.
- **Pizza Hut's official site.** Reading it needs a runner with a UAE IP, for
  example a self-hosted runner, or an Azure UAE North or AWS me-central-1 VM.

## Setup

1. Add the repository secret `DATABASE_URL` (Neon connection string):
   GitHub → Settings → Secrets and variables → Actions.
2. In Streamlit Community Cloud, set the same `DATABASE_URL` in the app secrets.
3. Run the first collection: Actions → *Live market collection* → *Run workflow*.

Local run:

```bash
python -m pip install -r requirements.txt
DATABASE_URL=... python -m src.live.run          # or omit DATABASE_URL to use local SQLite
streamlit run app.py
python -m unittest discover -v
```

Tables from the earlier version of the app (`price_observations`, `benchmarks`,
`promotions`, …) are left untouched in the database but are no longer read.
