-- Live market data: every row is written by an automated collector run against
-- a real public ordering page/API. Nothing here is typed in by hand.
-- SQLite syntax; src/db/connection.py translates it for PostgreSQL.

CREATE TABLE IF NOT EXISTS live_sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_key TEXT NOT NULL UNIQUE,          -- e.g. dominos|direct|dubai-marina
    brand_code TEXT NOT NULL,                 -- pizza_hut, dominos, papa_johns, freedom_pizza
    platform_code TEXT NOT NULL,              -- direct, deliveroo, talabat, careem, noon
    area_name TEXT NOT NULL,                  -- customer delivery area used for the check
    emirate_code TEXT NOT NULL DEFAULT 'DXB',
    branch_name TEXT,                         -- store the platform served the area from
    branch_ref TEXT,                          -- platform-specific store/restaurant id
    source_url TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS live_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_group TEXT NOT NULL,                  -- one id per scheduled job execution
    source_id INTEGER NOT NULL REFERENCES live_sources(id),
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL CHECK (status IN ('ok', 'partial', 'blocked', 'failed')),
    http_status INTEGER,
    error TEXT,
    items_count INTEGER NOT NULL DEFAULT 0,
    promos_count INTEGER NOT NULL DEFAULT 0,
    source_url TEXT,
    raw_sha256 TEXT,
    raw_gzip BLOB                             -- exact response body(ies), gzipped; pruned after 45 days
);
CREATE INDEX IF NOT EXISTS idx_live_runs_source ON live_runs(source_id, started_at);

CREATE TABLE IF NOT EXISTS live_menu_prices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL REFERENCES live_runs(id),
    source_id INTEGER NOT NULL REFERENCES live_sources(id),
    observed_at TEXT NOT NULL,
    item_ref TEXT,                            -- platform item/variant code
    category TEXT,                            -- category exactly as the platform labels it
    item_name TEXT NOT NULL,
    size_label TEXT,                          -- size exactly as the platform labels it
    crust TEXT,
    description TEXT,
    price REAL,                               -- AED customer-facing price on that platform
    original_price REAL,                      -- struck-through price when discounted
    is_available INTEGER NOT NULL DEFAULT 1,
    kind TEXT NOT NULL DEFAULT 'other',       -- pizza, side, dessert, drink, deal, other
    compare_key TEXT,                         -- kind|recipe|size for cross-brand matching
    image_url TEXT                            -- item photo as published by the platform
);
CREATE INDEX IF NOT EXISTS idx_live_prices_run ON live_menu_prices(run_id);
CREATE INDEX IF NOT EXISTS idx_live_prices_key ON live_menu_prices(compare_key);

CREATE TABLE IF NOT EXISTS live_fees (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL REFERENCES live_runs(id),
    source_id INTEGER NOT NULL REFERENCES live_sources(id),
    observed_at TEXT NOT NULL,
    delivery_fee REAL,
    service_fee REAL,
    service_fee_pct REAL,
    service_fee_cap REAL,
    small_order_fee REAL,
    small_order_threshold REAL,
    minimum_order REAL,
    delivery_eta TEXT,
    notes TEXT
);
CREATE INDEX IF NOT EXISTS idx_live_fees_run ON live_fees(run_id);

CREATE TABLE IF NOT EXISTS live_promotions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL REFERENCES live_runs(id),
    source_id INTEGER NOT NULL REFERENCES live_sources(id),
    observed_at TEXT NOT NULL,
    promo_ref TEXT,
    title TEXT NOT NULL,
    description TEXT,
    promo_code TEXT,
    price REAL,                               -- deal price when the deal is a fixed bundle price
    discount_pct REAL,
    discount_amount REAL,
    minimum_order REAL,
    valid_until TEXT,
    image_url TEXT
);
CREATE INDEX IF NOT EXISTS idx_live_promos_run ON live_promotions(run_id);

-- Talabat area listings: where each tracked brand appears in the pizza list for
-- an area, with its rating, delivery fee, minimum order, ETA and open status.
CREATE TABLE IF NOT EXISTS live_listings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL REFERENCES live_runs(id),
    observed_at TEXT NOT NULL,
    area_name TEXT NOT NULL,
    emirate_code TEXT NOT NULL,
    brand_code TEXT NOT NULL,
    vendor_name TEXT,
    branch_name TEXT,
    branch_ref TEXT,
    rank_position INTEGER,                    -- 1 = first pizza restaurant shown in the area
    total_listed INTEGER,
    rating REAL,
    ratings_count INTEGER,
    delivery_fee REAL,
    minimum_order REAL,
    delivery_eta TEXT,
    delivery_minutes INTEGER,
    open_status TEXT,                         -- as Talabat shows it (Open / Busy / Closed ...)
    offer_text TEXT,
    sponsored INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_live_listings_run ON live_listings(run_id);
CREATE INDEX IF NOT EXISTS idx_live_listings_brand ON live_listings(brand_code, observed_at);

CREATE TABLE IF NOT EXISTS live_subscribers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    email TEXT NOT NULL UNIQUE,
    token TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS live_briefings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    briefing_date TEXT NOT NULL UNIQUE,       -- Dubai calendar date
    sent_at TEXT NOT NULL,
    recipients INTEGER NOT NULL
);
