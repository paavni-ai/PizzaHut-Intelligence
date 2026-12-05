"""Persistence and read models for automated live market collection."""
from __future__ import annotations

import gzip
import hashlib
import json
import re
import secrets
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional
from zoneinfo import ZoneInfo

from src.db.connection import get_connection
from src.live.matching import classify_item

UAE_TZ = ZoneInfo("Asia/Dubai")
SCHEMA_PATH = Path(__file__).with_name("schema.sql")
RAW_RETENTION_DAYS = 14   # keeps the free database tier well inside its limit

# Core brands get full menu collection on every platform that works; the other
# chains are collected from Talabat.
BRANDS = {
    "pizza_hut": "Pizza Hut",
    "dominos": "Domino's",
    "papa_johns": "Papa John's",
    "freedom_pizza": "Freedom Pizza",
    "little_caesars": "Little Caesars",
    "dodo_pizza": "Dodo Pizza",
    "pizza_800": "800 Pizza",
    "maestro_pizza": "Maestro Pizza",
    "papa_murphys": "Papa Murphy's",
    "market": "Market scan",
    "all_brands": "All brands",
}
CORE_BRANDS = ["pizza_hut", "dominos", "papa_johns", "freedom_pizza"]
PLATFORMS = {
    "direct": "Brand website / app",
    "deliveroo": "Deliveroo",
    "talabat": "Talabat",
    "careem": "Careem Food",
    "noon": "Noon Food",
}


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone(UAE_TZ).isoformat(timespec="seconds")


def _since(days: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).astimezone(UAE_TZ).isoformat(timespec="seconds")


@dataclass
class MenuItem:
    item_name: str
    price: Optional[float]
    category: Optional[str] = None
    size_label: Optional[str] = None
    crust: Optional[str] = None
    description: Optional[str] = None
    original_price: Optional[float] = None
    is_available: bool = True
    item_ref: Optional[str] = None
    kind_hint: Optional[str] = None      # platform's own product type: pizza, side, dessert, drink
    image_url: Optional[str] = None


@dataclass
class Fees:
    delivery_fee: Optional[float] = None
    service_fee: Optional[float] = None
    service_fee_pct: Optional[float] = None
    service_fee_cap: Optional[float] = None
    small_order_fee: Optional[float] = None
    small_order_threshold: Optional[float] = None
    minimum_order: Optional[float] = None
    delivery_eta: Optional[str] = None
    notes: Optional[str] = None

    def has_any(self) -> bool:
        return any(v is not None for k, v in self.__dict__.items() if k != "notes")


@dataclass
class Promotion:
    title: str
    description: Optional[str] = None
    promo_code: Optional[str] = None
    price: Optional[float] = None
    discount_pct: Optional[float] = None
    discount_amount: Optional[float] = None
    minimum_order: Optional[float] = None
    valid_until: Optional[str] = None
    promo_ref: Optional[str] = None
    image_url: Optional[str] = None


@dataclass
class Listing:
    brand_code: str
    vendor_name: Optional[str] = None
    branch_name: Optional[str] = None
    branch_ref: Optional[str] = None
    rank_position: Optional[int] = None
    total_listed: Optional[int] = None
    rating: Optional[float] = None
    ratings_count: Optional[int] = None
    delivery_fee: Optional[float] = None
    minimum_order: Optional[float] = None
    delivery_eta: Optional[str] = None
    delivery_minutes: Optional[int] = None
    open_status: Optional[str] = None
    offer_text: Optional[str] = None
    sponsored: bool = False


@dataclass
class CollectionResult:
    brand_code: str
    platform_code: str
    area_name: str
    emirate_code: str = "DXB"
    status: str = "ok"                     # ok | partial | blocked | failed
    source_url: Optional[str] = None
    branch_name: Optional[str] = None
    branch_ref: Optional[str] = None
    http_status: Optional[int] = None
    error: Optional[str] = None
    items: list[MenuItem] = field(default_factory=list)
    fees: Optional[Fees] = None
    promotions: list[Promotion] = field(default_factory=list)
    listings: list[Listing] = field(default_factory=list)
    raw: list[bytes] = field(default_factory=list)
    started_at: str = field(default_factory=now_iso)

    @property
    def source_key(self) -> str:
        area = "-".join(self.area_name.casefold().split())
        return f"{self.brand_code}|{self.platform_code}|{area}"


_ADDED_COLUMNS = (
    ("live_menu_prices", "image_url", "TEXT"),
    ("live_promotions", "image_url", "TEXT"),
    ("live_runs", "menu_hash", "TEXT"),
    ("live_runs", "menu_run_id", "INTEGER"),
)


def schema_version() -> str:
    """Changes whenever the table definitions change, so callers that cache the
    schema check (the dashboard) re-run it after a deploy."""
    return hashlib.sha256((SCHEMA_PATH.read_text(encoding="utf-8") + repr(_ADDED_COLUMNS)).encode()).hexdigest()[:12]


def ensure_live_schema(db_path: Optional[str] = None) -> None:
    conn = get_connection(db_path)
    try:
        conn.cursor().executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        conn.commit()
        # Columns added after the first release: add them to existing databases.
        for table, column, ctype in _ADDED_COLUMNS:
            try:
                conn.execute(f"SELECT {column} FROM {table} LIMIT 1").fetchall()
            except Exception:
                conn.rollback()
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ctype}")
                conn.commit()
    finally:
        conn.close()


def _upsert_source(conn: Any, result: CollectionResult) -> int:
    row = conn.execute("SELECT id FROM live_sources WHERE source_key = ?", (result.source_key,)).fetchone()
    if row:
        # Keep the branch the platform most recently served this area from
        # (only successful runs update it; a failure must not erase it).
        if result.status in ("ok", "partial") and (result.branch_name or result.branch_ref or result.source_url):
            conn.execute(
                """UPDATE live_sources SET branch_name = COALESCE(?, branch_name),
                       branch_ref = COALESCE(?, branch_ref), source_url = COALESCE(?, source_url)
                   WHERE id = ?""",
                (result.branch_name, result.branch_ref, result.source_url, row["id"]),
            )
        return row["id"]
    cur = conn.execute(
        """INSERT INTO live_sources (source_key, brand_code, platform_code, area_name, emirate_code,
               branch_name, branch_ref, source_url)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
        (result.source_key, result.brand_code, result.platform_code, result.area_name,
         result.emirate_code, result.branch_name, result.branch_ref, result.source_url),
    )
    return cur.lastrowid


def menu_hash(items: list[MenuItem]) -> str:
    rows = sorted(json.dumps([i.item_name, i.size_label, i.crust, i.category, i.price, i.original_price,
                              i.is_available, i.image_url], ensure_ascii=False) for i in items)
    return hashlib.sha256("\n".join(rows).encode()).hexdigest()


def save_result(result: CollectionResult, run_group: str, db_path: Optional[str] = None) -> int:
    """Persist one collector result atomically. Returns the live_runs id.

    Menu rows are written only when a source's menu differs from its last stored
    version; an unchanged run points at that version (``menu_run_id``). Raw
    responses are kept only for runs that stored a new version or failed.
    """
    if result.status == "ok" and not result.items and not result.listings:
        result.status = "partial"
        result.error = result.error or "Source responded but no priced menu items were parsed."
    observed = now_iso()
    conn = get_connection(db_path)
    try:
        source_id = _upsert_source(conn, result)
        m_hash = menu_hash(result.items) if result.items else None
        previous = None
        if m_hash:
            # Reuse only when the source's most recent stored menu is identical
            # (A -> B -> A is a real change back and gets its own version).
            latest = conn.execute(
                """SELECT menu_hash, COALESCE(menu_run_id, id) AS version_id FROM live_runs
                   WHERE source_id = ? AND items_count > 0 AND status IN ('ok','partial')
                   ORDER BY started_at DESC, id DESC LIMIT 1""", (source_id,)).fetchone()
            if latest and latest["menu_hash"] == m_hash:
                previous = latest
        store_rows = bool(result.items) and previous is None
        raw_blob = raw_hash = None
        if result.raw and (store_rows or result.listings or result.status not in ("ok",)):
            joined = b"\n\n----- next response -----\n\n".join(result.raw)
            raw_hash = hashlib.sha256(joined).hexdigest()
            raw_blob = gzip.compress(joined, compresslevel=9)
        run_id = conn.execute(
            """INSERT INTO live_runs (run_group, source_id, started_at, finished_at, status, http_status,
                   error, items_count, promos_count, source_url, raw_sha256, raw_gzip, menu_hash, menu_run_id)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (run_group, source_id, result.started_at, observed, result.status, result.http_status,
             (result.error or "")[:2000] or None, len(result.items) or len(result.listings),
             len(result.promotions), result.source_url, raw_hash, raw_blob, m_hash,
             previous["version_id"] if previous else None),
        ).lastrowid
        if store_rows:
            conn.execute("UPDATE live_runs SET menu_run_id = ? WHERE id = ?", (run_id, run_id))
            for item in result.items:
                kind, compare_key = classify_item(item.item_name, item.category, item.size_label,
                                                  result.brand_code, item.kind_hint)
                conn.execute(
                    """INSERT INTO live_menu_prices (run_id, source_id, observed_at, item_ref, category, item_name,
                           size_label, crust, description, price, original_price, is_available, kind,
                           compare_key, image_url)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (run_id, source_id, observed, item.item_ref, item.category, item.item_name.strip(),
                     item.size_label, item.crust, (item.description or "")[:1000] or None, item.price,
                     item.original_price, 1 if item.is_available else 0, kind, compare_key, item.image_url),
                )
        if result.fees and result.fees.has_any():
            f = result.fees
            conn.execute(
                """INSERT INTO live_fees (run_id, source_id, observed_at, delivery_fee, service_fee,
                       service_fee_pct, service_fee_cap, small_order_fee, small_order_threshold,
                       minimum_order, delivery_eta, notes)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (run_id, source_id, observed, f.delivery_fee, f.service_fee, f.service_fee_pct,
                 f.service_fee_cap, f.small_order_fee, f.small_order_threshold, f.minimum_order,
                 f.delivery_eta, f.notes),
            )
        for p in result.promotions:
            conn.execute(
                """INSERT INTO live_promotions (run_id, source_id, observed_at, promo_ref, title, description,
                       promo_code, price, discount_pct, discount_amount, minimum_order, valid_until, image_url)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (run_id, source_id, observed, p.promo_ref, p.title.strip()[:300],
                 (p.description or "")[:1500] or None, p.promo_code, p.price, p.discount_pct,
                 p.discount_amount, p.minimum_order, p.valid_until, p.image_url),
            )
        for li in result.listings:
            d = asdict(li)
            conn.execute(
                """INSERT INTO live_listings (run_id, observed_at, area_name, emirate_code, brand_code, vendor_name,
                       branch_name, branch_ref, rank_position, total_listed, rating, ratings_count, delivery_fee,
                       minimum_order, delivery_eta, delivery_minutes, open_status, offer_text, sponsored)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (run_id, observed, result.area_name, result.emirate_code, d["brand_code"], d["vendor_name"],
                 d["branch_name"], d["branch_ref"], d["rank_position"], d["total_listed"], d["rating"],
                 d["ratings_count"], d["delivery_fee"], d["minimum_order"], d["delivery_eta"],
                 d["delivery_minutes"], d["open_status"], (d["offer_text"] or "")[:300] or None,
                 1 if d["sponsored"] else 0),
            )
        conn.commit()
        return run_id
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def prune_raw_snapshots(db_path: Optional[str] = None) -> None:
    conn = get_connection(db_path)
    try:
        conn.execute("UPDATE live_runs SET raw_gzip = NULL WHERE started_at < ? AND raw_gzip IS NOT NULL",
                     (_since(RAW_RETENTION_DAYS),))
        conn.commit()
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Read models
# ---------------------------------------------------------------------------
_LATEST_RUNS = """
    SELECT r.* FROM live_runs r
    WHERE r.id = (SELECT r2.id FROM live_runs r2
                  WHERE r2.source_id = r.source_id AND r2.status IN ('ok', 'partial') AND r2.items_count > 0
                  ORDER BY r2.started_at DESC, r2.id DESC LIMIT 1)
"""
# Runs that stored a menu version (pre-dedupe runs have menu_run_id NULL and stored their own rows).
_VERSIONS = """
    SELECT r.id, r.source_id, r.started_at, ROW_NUMBER() OVER (
        PARTITION BY r.source_id ORDER BY r.started_at DESC, r.id DESC) AS rn
    FROM live_runs r
    WHERE r.status IN ('ok','partial') AND r.items_count > 0
      AND (r.menu_run_id = r.id OR (r.menu_run_id IS NULL AND r.menu_hash IS NULL))
      AND EXISTS (SELECT 1 FROM live_menu_prices m WHERE m.run_id = r.id)
"""


def _rows(sql: str, params: tuple = (), db_path: Optional[str] = None) -> list[dict[str, Any]]:
    conn = get_connection(db_path)
    try:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()


def get_sources_status(db_path: Optional[str] = None) -> list[dict[str, Any]]:
    """Every source with its most recent attempt and most recent successful run."""
    return _rows(
        """SELECT s.*, last.status AS last_status, last.started_at AS last_attempt_at,
                  last.error AS last_error, last.http_status AS last_http_status,
                  good.started_at AS last_success_at, good.items_count AS last_items,
                  good.promos_count AS last_promos
           FROM live_sources s
           LEFT JOIN live_runs last ON last.id = (SELECT id FROM live_runs WHERE source_id = s.id
                                                  ORDER BY started_at DESC, id DESC LIMIT 1)
           LEFT JOIN live_runs good ON good.id = (SELECT id FROM live_runs WHERE source_id = s.id
                                                  AND status IN ('ok','partial') AND items_count > 0
                                                  ORDER BY started_at DESC, id DESC LIMIT 1)
           ORDER BY s.brand_code, s.platform_code, s.area_name""",
        db_path=db_path,
    )


def get_latest_menu(db_path: Optional[str] = None) -> list[dict[str, Any]]:
    """Every item/price from each source's latest successful run (via its stored menu version)."""
    return _rows(
        f"""WITH latest AS ({_LATEST_RUNS})
            SELECT m.*, s.brand_code, s.platform_code, s.area_name, s.emirate_code, s.branch_name,
                   l.started_at AS run_at, l.source_url AS run_source_url
            FROM latest l JOIN live_menu_prices m ON m.run_id = COALESCE(l.menu_run_id, l.id)
            JOIN live_sources s ON s.id = l.source_id
            WHERE s.brand_code <> 'market'
            ORDER BY s.brand_code, s.platform_code, m.category, m.item_name, m.price""",
        db_path=db_path,
    )


def get_latest_fees(db_path: Optional[str] = None) -> list[dict[str, Any]]:
    return _rows(
        """SELECT f.*, s.brand_code, s.platform_code, s.area_name, s.branch_name, r.source_url AS run_source_url
           FROM live_fees f JOIN live_sources s ON s.id = f.source_id JOIN live_runs r ON r.id = f.run_id
           WHERE f.id = (SELECT f2.id FROM live_fees f2 WHERE f2.source_id = f.source_id
                         ORDER BY f2.observed_at DESC, f2.id DESC LIMIT 1)
           ORDER BY s.brand_code, s.platform_code, s.area_name""",
        db_path=db_path,
    )


def get_latest_promotions(db_path: Optional[str] = None) -> list[dict[str, Any]]:
    """Promotions shown on each source in its latest run that returned data."""
    return _rows(
        """WITH latest AS (
               SELECT r.* FROM live_runs r
               WHERE r.id = (SELECT r2.id FROM live_runs r2 WHERE r2.source_id = r.source_id
                             AND r2.status IN ('ok','partial')
                             ORDER BY r2.started_at DESC, r2.id DESC LIMIT 1))
           SELECT p.*, s.brand_code, s.platform_code, s.area_name, s.branch_name,
                  l.source_url AS run_source_url
           FROM latest l JOIN live_promotions p ON p.run_id = l.id JOIN live_sources s ON s.id = l.source_id
           ORDER BY s.brand_code, s.platform_code, p.title""",
        db_path=db_path,
    )


def get_promotion_timeline(days: int = 60, db_path: Optional[str] = None) -> list[dict[str, Any]]:
    """Each offer per source with when it was first and last seen, and the source's latest run time."""
    return _rows(
        """SELECT s.brand_code, s.platform_code, s.area_name, p.title,
                  MIN(p.observed_at) AS first_seen, MAX(p.observed_at) AS last_seen,
                  MAX(p.price) AS price, MAX(p.discount_pct) AS discount_pct,
                  (SELECT MAX(r.started_at) FROM live_runs r WHERE r.source_id = s.id
                       AND r.status IN ('ok','partial')) AS source_latest,
                  (SELECT MIN(r.started_at) FROM live_runs r WHERE r.source_id = s.id
                       AND r.status IN ('ok','partial')) AS source_first
           FROM live_promotions p JOIN live_sources s ON s.id = p.source_id
           WHERE p.observed_at >= ?
           GROUP BY s.id, s.brand_code, s.platform_code, s.area_name, p.title""",
        (_since(days),), db_path,
    )


def get_price_history(compare_key: Optional[str] = None, brand_code: Optional[str] = None,
                      days: int = 90, db_path: Optional[str] = None) -> list[dict[str, Any]]:
    """Price at every stored menu version (a step series: a price holds until the next version)."""
    sql = """SELECT m.observed_at, m.item_name, m.size_label, m.price, m.compare_key, m.kind,
                    s.brand_code, s.platform_code, s.area_name
             FROM live_menu_prices m JOIN live_sources s ON s.id = m.source_id
             WHERE m.observed_at >= ? AND m.price IS NOT NULL"""
    params: list[Any] = [_since(days)]
    if compare_key:
        sql += " AND m.compare_key = ?"
        params.append(compare_key)
    else:
        sql += " AND m.compare_key IS NOT NULL"
    if brand_code:
        sql += " AND s.brand_code = ?"
        params.append(brand_code)
    sql += " ORDER BY m.observed_at"
    return _rows(sql, tuple(params), db_path)


def get_price_changes(days: float = 7, db_path: Optional[str] = None) -> list[dict[str, Any]]:
    """Price changes between consecutive stored menu versions in the last ``days``."""
    return _rows(
        f"""WITH v AS ({_VERSIONS}),
           vp AS (SELECT m.run_id, m.item_name, COALESCE(m.size_label,'') AS size_label,
                         COALESCE(m.crust,'') AS crust, MIN(m.price) AS price
                  FROM live_menu_prices m WHERE m.price IS NOT NULL
                    AND m.run_id IN (SELECT id FROM v)
                  GROUP BY m.run_id, m.item_name, COALESCE(m.size_label,''), COALESCE(m.crust,''))
           SELECT s.brand_code, s.platform_code, s.area_name, cur.item_name, cur.size_label, cur.crust,
                  prev.price AS previous_price, cur.price AS current_price,
                  pv.started_at AS previous_at, cv.started_at AS current_at
           FROM v cv JOIN v pv ON pv.source_id = cv.source_id AND pv.rn = cv.rn + 1
           JOIN vp cur ON cur.run_id = cv.id
           JOIN vp prev ON prev.run_id = pv.id AND prev.item_name = cur.item_name
                AND prev.size_label = cur.size_label AND prev.crust = cur.crust
           JOIN live_sources s ON s.id = cv.source_id
           WHERE cv.started_at >= ? AND prev.price <> cur.price
           ORDER BY cv.started_at DESC, s.brand_code, cur.item_name""",
        (_since(days),), db_path,
    )


def get_menu_changes(days: float = 7, db_path: Optional[str] = None) -> list[dict[str, Any]]:
    """Items added to or removed from a menu between consecutive versions in the last ``days``."""
    return _rows(
        f"""WITH v AS ({_VERSIONS}),
           pairs AS (SELECT cv.id AS cur_id, pv.id AS prev_id, cv.source_id, cv.started_at
                     FROM v cv JOIN v pv ON pv.source_id = cv.source_id AND pv.rn = cv.rn + 1
                     WHERE cv.started_at >= ?)
           SELECT 'added' AS change, s.brand_code, s.platform_code, s.area_name, m.item_name,
                  MIN(m.price) AS price, MAX(m.image_url) AS image_url, p.started_at AS changed_at
           FROM pairs p JOIN live_menu_prices m ON m.run_id = p.cur_id JOIN live_sources s ON s.id = p.source_id
           WHERE NOT EXISTS (SELECT 1 FROM live_menu_prices o WHERE o.run_id = p.prev_id AND o.item_name = m.item_name)
           GROUP BY s.brand_code, s.platform_code, s.area_name, m.item_name, p.started_at
           UNION ALL
           SELECT 'removed' AS change, s.brand_code, s.platform_code, s.area_name, m.item_name,
                  MIN(m.price) AS price, MAX(m.image_url) AS image_url, p.started_at AS changed_at
           FROM pairs p JOIN live_menu_prices m ON m.run_id = p.prev_id JOIN live_sources s ON s.id = p.source_id
           WHERE NOT EXISTS (SELECT 1 FROM live_menu_prices o WHERE o.run_id = p.cur_id AND o.item_name = m.item_name)
           GROUP BY s.brand_code, s.platform_code, s.area_name, m.item_name, p.started_at
           ORDER BY changed_at DESC""",
        (_since(days),), db_path,
    )


def get_latest_listings(db_path: Optional[str] = None) -> list[dict[str, Any]]:
    """Latest Talabat area-scan rows per area."""
    return _rows(
        """SELECT li.* FROM live_listings li
           WHERE li.run_id = (SELECT r.id FROM live_runs r JOIN live_sources s ON s.id = r.source_id
                              WHERE s.brand_code = 'market' AND s.area_name = li.area_name
                                AND r.status IN ('ok','partial') AND r.items_count > 0
                              ORDER BY r.started_at DESC, r.id DESC LIMIT 1)
           ORDER BY li.emirate_code, li.area_name, li.rank_position""",
        db_path=db_path,
    )


def get_listing_history(days: int = 90, db_path: Optional[str] = None) -> list[dict[str, Any]]:
    return _rows("SELECT * FROM live_listings WHERE observed_at >= ? ORDER BY observed_at",
                 (_since(days),), db_path)


def get_run_log(limit: int = 200, db_path: Optional[str] = None) -> list[dict[str, Any]]:
    return _rows(
        """SELECT r.id, r.run_group, r.started_at, r.finished_at, r.status, r.http_status, r.error,
                  r.items_count, r.promos_count, r.source_url, r.raw_sha256, (r.raw_gzip IS NOT NULL) AS has_raw,
                  s.brand_code, s.platform_code, s.area_name
           FROM live_runs r JOIN live_sources s ON s.id = r.source_id
           ORDER BY r.started_at DESC, r.id DESC LIMIT ?""",
        (limit,), db_path,
    )


def get_runs(ids: list[int], db_path: Optional[str] = None) -> list[dict[str, Any]]:
    """Run records for evidence links, including whether the raw response is still retained."""
    ids = sorted({int(i) for i in ids})
    if not ids:
        return []
    marks = ",".join("?" for _ in ids)
    return _rows(
        f"""SELECT r.id, r.started_at, r.status, r.http_status, r.source_url, r.raw_sha256,
                   (r.raw_gzip IS NOT NULL) AS has_raw, s.brand_code, s.platform_code, s.area_name
            FROM live_runs r JOIN live_sources s ON s.id = r.source_id
            WHERE r.id IN ({marks}) ORDER BY r.started_at DESC""",
        tuple(ids), db_path,
    )


def get_raw_snapshot(run_id: int, db_path: Optional[str] = None) -> Optional[bytes]:
    conn = get_connection(db_path)
    try:
        row = conn.execute("SELECT raw_gzip FROM live_runs WHERE id = ?", (run_id,)).fetchone()
        if not row or row["raw_gzip"] is None:
            return None
        return gzip.decompress(bytes(row["raw_gzip"]))
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Briefing subscribers
# ---------------------------------------------------------------------------
EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+'-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")


def add_subscriber(email: str, db_path: Optional[str] = None) -> str:
    """Subscribe (or re-activate) an email address. Returns 'added', 'reactivated' or 'exists'."""
    email = (email or "").strip().lower()
    if not EMAIL_RE.match(email) or len(email) > 254:
        raise ValueError("Please enter a valid email address.")
    conn = get_connection(db_path)
    try:
        row = conn.execute("SELECT id, active FROM live_subscribers WHERE email = ?", (email,)).fetchone()
        if row:
            if row["active"]:
                return "exists"
            conn.execute("UPDATE live_subscribers SET active = 1 WHERE id = ?", (row["id"],))
            conn.commit()
            return "reactivated"
        conn.execute("INSERT INTO live_subscribers (email, token, created_at, active) VALUES (?, ?, ?, 1)",
                     (email, secrets.token_urlsafe(24), now_iso()))
        conn.commit()
        return "added"
    finally:
        conn.close()


def unsubscribe(token: str, db_path: Optional[str] = None) -> bool:
    conn = get_connection(db_path)
    try:
        row = conn.execute("SELECT id FROM live_subscribers WHERE token = ? AND active = 1", (token,)).fetchone()
        if not row:
            return False
        conn.execute("UPDATE live_subscribers SET active = 0 WHERE id = ?", (row["id"],))
        conn.commit()
        return True
    finally:
        conn.close()


def active_subscribers(db_path: Optional[str] = None) -> list[dict[str, Any]]:
    return _rows("SELECT email, token FROM live_subscribers WHERE active = 1 ORDER BY id", db_path=db_path)


def briefing_sent_on(day: str, db_path: Optional[str] = None) -> bool:
    return bool(_rows("SELECT 1 FROM live_briefings WHERE briefing_date = ?", (day,), db_path))


def mark_briefing_sent(day: str, recipients: int, db_path: Optional[str] = None) -> None:
    conn = get_connection(db_path)
    try:
        conn.execute("INSERT INTO live_briefings (briefing_date, sent_at, recipients) VALUES (?, ?, ?)",
                     (day, now_iso(), recipients))
        conn.commit()
    finally:
        conn.close()
