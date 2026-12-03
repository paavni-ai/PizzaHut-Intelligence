"""Persistence and read models for automated live market collection."""
from __future__ import annotations

import gzip
import hashlib
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional
from zoneinfo import ZoneInfo

from src.db.connection import get_connection
from src.live.matching import classify_item

UAE_TZ = ZoneInfo("Asia/Dubai")
SCHEMA_PATH = Path(__file__).with_name("schema.sql")
RAW_RETENTION_DAYS = 45

BRANDS = {
    "pizza_hut": "Pizza Hut",
    "dominos": "Domino's",
    "papa_johns": "Papa John's",
    "freedom_pizza": "Freedom Pizza",
}
PLATFORMS = {
    "direct": "Brand website / app",
    "deliveroo": "Deliveroo",
    "talabat": "Talabat",
    "careem": "Careem Food",
    "noon": "Noon Food",
}


def now_iso() -> str:
    return datetime.now(timezone.utc).astimezone(UAE_TZ).isoformat(timespec="seconds")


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
    raw: list[bytes] = field(default_factory=list)
    started_at: str = field(default_factory=now_iso)

    @property
    def source_key(self) -> str:
        area = "-".join(self.area_name.casefold().split())
        return f"{self.brand_code}|{self.platform_code}|{area}"


def ensure_live_schema(db_path: Optional[str] = None) -> None:
    conn = get_connection(db_path)
    try:
        script = SCHEMA_PATH.read_text(encoding="utf-8")
        cursor = conn.cursor()
        cursor.executescript(script)
        conn.commit()
        # Columns added after the first release: add them to existing databases.
        for table, column in (("live_menu_prices", "image_url"), ("live_promotions", "image_url")):
            try:
                conn.execute(f"SELECT {column} FROM {table} LIMIT 1").fetchall()
            except Exception:
                conn.rollback()
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} TEXT")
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


def save_result(result: CollectionResult, run_group: str, db_path: Optional[str] = None) -> int:
    """Persist one collector result atomically. Returns the live_runs id."""
    if result.status == "ok" and not result.items:
        result.status = "partial"
        result.error = result.error or "Source responded but no priced menu items were parsed."
    raw_blob = None
    raw_hash = None
    if result.raw:
        joined = b"\n\n----- next response -----\n\n".join(result.raw)
        raw_hash = hashlib.sha256(joined).hexdigest()
        raw_blob = gzip.compress(joined, compresslevel=9)
    observed = now_iso()
    conn = get_connection(db_path)
    try:
        source_id = _upsert_source(conn, result)
        run_id = conn.execute(
            """INSERT INTO live_runs (run_group, source_id, started_at, finished_at, status, http_status,
                   error, items_count, promos_count, source_url, raw_sha256, raw_gzip)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (run_group, source_id, result.started_at, observed, result.status, result.http_status,
             (result.error or "")[:2000] or None, len(result.items), len(result.promotions),
             result.source_url, raw_hash, raw_blob),
        ).lastrowid
        for item in result.items:
            kind, compare_key = classify_item(item.item_name, item.category, item.size_label, result.brand_code,
                                             item.kind_hint)
            conn.execute(
                """INSERT INTO live_menu_prices (run_id, source_id, observed_at, item_ref, category, item_name,
                       size_label, crust, description, price, original_price, is_available, kind, compare_key,
                       image_url)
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
        conn.commit()
        return run_id
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def prune_raw_snapshots(db_path: Optional[str] = None) -> None:
    cutoff = (datetime.now(timezone.utc) - timedelta(days=RAW_RETENTION_DAYS)).astimezone(UAE_TZ).isoformat()
    conn = get_connection(db_path)
    try:
        conn.execute("UPDATE live_runs SET raw_gzip = NULL WHERE started_at < ? AND raw_gzip IS NOT NULL", (cutoff,))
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
    """Every item/price from each source's latest successful run."""
    return _rows(
        f"""WITH latest AS ({_LATEST_RUNS})
            SELECT m.*, s.brand_code, s.platform_code, s.area_name, s.emirate_code, s.branch_name,
                   l.started_at AS run_at, l.source_url AS run_source_url
            FROM latest l JOIN live_menu_prices m ON m.run_id = l.id
            JOIN live_sources s ON s.id = l.source_id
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


def get_price_history(compare_key: Optional[str] = None, brand_code: Optional[str] = None,
                      days: int = 90, db_path: Optional[str] = None) -> list[dict[str, Any]]:
    since = (datetime.now(timezone.utc) - timedelta(days=days)).astimezone(UAE_TZ).isoformat()
    sql = """SELECT m.observed_at, m.item_name, m.size_label, m.price, m.compare_key, m.kind,
                    s.brand_code, s.platform_code, s.area_name
             FROM live_menu_prices m JOIN live_sources s ON s.id = m.source_id
             WHERE m.observed_at >= ? AND m.price IS NOT NULL"""
    params: list[Any] = [since]
    if compare_key:
        sql += " AND m.compare_key = ?"
        params.append(compare_key)
    if brand_code:
        sql += " AND s.brand_code = ?"
        params.append(brand_code)
    sql += " ORDER BY m.observed_at"
    return _rows(sql, tuple(params), db_path)


def get_price_changes(db_path: Optional[str] = None) -> list[dict[str, Any]]:
    """Items whose price differs between each source's two latest successful runs."""
    return _rows(
        """WITH ranked AS (
               SELECT r.id, r.source_id, r.started_at, ROW_NUMBER() OVER (
                   PARTITION BY r.source_id ORDER BY r.started_at DESC, r.id DESC) AS rn
               FROM live_runs r WHERE r.status IN ('ok','partial') AND r.items_count > 0)
           SELECT s.brand_code, s.platform_code, s.area_name, cur.item_name, cur.size_label,
                  prev.price AS previous_price, cur.price AS current_price,
                  pr.started_at AS previous_at, cr.started_at AS current_at
           FROM ranked cr JOIN ranked pr ON pr.source_id = cr.source_id AND cr.rn = 1 AND pr.rn = 2
           JOIN live_menu_prices cur ON cur.run_id = cr.id
           JOIN live_menu_prices prev ON prev.run_id = pr.id
                AND prev.item_name = cur.item_name
                AND COALESCE(prev.size_label,'') = COALESCE(cur.size_label,'')
                AND COALESCE(prev.crust,'') = COALESCE(cur.crust,'')
           JOIN live_sources s ON s.id = cr.source_id
           WHERE prev.price IS NOT NULL AND cur.price IS NOT NULL AND prev.price <> cur.price
           ORDER BY s.brand_code, cur.item_name""",
        db_path=db_path,
    )


def get_run_log(limit: int = 200, db_path: Optional[str] = None) -> list[dict[str, Any]]:
    return _rows(
        """SELECT r.id, r.run_group, r.started_at, r.finished_at, r.status, r.http_status, r.error,
                  r.items_count, r.promos_count, r.source_url, r.raw_sha256,
                  s.brand_code, s.platform_code, s.area_name
           FROM live_runs r JOIN live_sources s ON s.id = r.source_id
           ORDER BY r.started_at DESC, r.id DESC LIMIT ?""",
        (limit,), db_path,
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
