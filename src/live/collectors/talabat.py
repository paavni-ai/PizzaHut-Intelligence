"""Talabat UAE — each brand's branch serving a delivery area.

1. The area's pizza listing (/uae/restaurants/{areaId}/{slug}?cuisine=pizza)
   gives, per brand: the serving branch, delivery fee, minimum order, delivery
   time and any offer text Talabat shows on the restaurant card.
2. The branch menu page (/uae/restaurant/{branchId}/{branchSlug}?aid={areaId})
   embeds the full menu: every item with its price, struck-through old price
   when discounted, and section.
3. For pizzas, the listed price is only the starting option. The same choices
   endpoint the page calls when a customer opens an item
   (/nextMenuBff/branch-menus/{branchId}/items/{itemId}/choices) gives each
   required size and crust option; one row is stored per size x crust with its
   real total (base + size + crust). Optional toppings are not added.

Talabat is behind Cloudflare and sometimes refuses requests; those runs are
recorded as "blocked" — the protection is never bypassed. Talabat's service fee
is only computed at checkout and is not shown on these pages.
"""
from __future__ import annotations

import json
import re
import time
from typing import Iterable, Optional

from src.live.collectors import SourceBlocked, fetch, money, session
from src.live.matching import classify_item, normalize_size
from src.live.store import CollectionResult, Fees, Listing, MenuItem, Promotion

BASE = "https://www.talabat.com"
TALABAT_AREAS = {"Dubai Marina": (1272, "dubai-marina"), "Downtown Dubai": (1258, "downtown-burj-khalifa")}
BRAND_PATTERNS = {
    "pizza_hut": re.compile(r"^\s*pizza\s*hut\b", re.I),
    "dominos": re.compile(r"^\s*domino[\'’]?s(?!.*\bold\b)", re.I),
    "papa_johns": re.compile(r"^\s*papa\s*john[\'’]?s", re.I),
    "freedom_pizza": re.compile(r"^\s*freedom\s+pizza", re.I),
    "little_caesars": re.compile(r"^\s*little\s+caesar", re.I),
    "dodo_pizza": re.compile(r"^\s*dodo\s+pizza", re.I),
    "pizza_800": re.compile(r"^\s*800\s*pizza", re.I),
    "maestro_pizza": re.compile(r"^\s*maestro\s+pizza", re.I),
    "papa_murphys": re.compile(r"^\s*papa\s+murphy", re.I),
}
# UAE-wide market scan: Talabat area id, slug, display name, emirate.
MARKET_AREAS = [
    (1272, "dubai-marina", "Dubai Marina", "DXB"),
    (1258, "downtown-burj-khalifa", "Downtown Dubai", "DXB"),
    (1308, "jumeirah-lakes-towers-jlt", "JLT", "DXB"),
    (1252, "business-bay", "Business Bay", "DXB"),
    (1174, "al-barsha-1", "Al Barsha", "DXB"),
    (1310, "jumeirah-village-circle-jvc", "JVC", "DXB"),
    (1315, "mirdif", "Mirdif", "DXB"),
    (1277, "dubai-silicon-oasis", "Dubai Silicon Oasis", "DXB"),
    (1492, "reem-island", "Al Reem Island", "AUH"),
    (1441, "al-khalidiyah", "Al Khalidiyah", "AUH"),
    (6926, "khalifa-city", "Khalifa City", "AUH"),
    (1530, "al-majaz-1", "Al Majaz", "SHJ"),
    (1562, "al-taawun", "Al Taawun", "SHJ"),
    (4174, "al-nuaimia-1", "Al Nuaimia", "AJM"),
    (2429, "al-nakheel-area", "Al Nakheel", "RAK"),
    (1874, "al-jimi", "Al Jimi", "AAN"),
    (3904, "old-fujairah-city", "Fujairah City", "FUJ"),
]
MARKET_MAX_PAGES = 10
MAX_LISTING_PAGES = 8
PAUSE_S = 3
CHOICE_PAUSE_S = 1.0
MAX_COMBOS_PER_ITEM = 16
SIZE_IN_NAME = re.compile(r"\b(small|medium|large|x-?large|xl|personal)\b", re.I)
_NEXT = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.S)


def _next_data(html: str) -> dict:
    m = _NEXT.search(html)
    if not m:
        raise ValueError("Page did not include its embedded data (layout changed or challenge page).")
    return json.loads(m.group(1))


def _get(s, url: str):
    """One polite retry after a pause; a second refusal is reported as blocked."""
    try:
        return fetch(s, url, retries=1, timeout=40)
    except SourceBlocked:
        time.sleep(20)
        return fetch(s, url, retries=0, timeout=40)


def find_branches(s, area_id: int, slug: str) -> tuple[dict[str, dict], list[bytes]]:
    """Talabat's listing order varies between requests, so a brand missed on the
    first pass is looked for again on a second pass."""
    found: dict[str, dict] = {}
    raws: list[bytes] = []
    for _pass in range(2):
        _scan_listing(s, area_id, slug, found, raws)
        if len(found) == len(BRAND_PATTERNS):
            break
        time.sleep(PAUSE_S * 3)
    return found, raws


def _scan_listing(s, area_id: int, slug: str, found: dict, raws: list) -> None:
    for page in range(1, MAX_LISTING_PAGES + 1):
        resp = _get(s, f"{BASE}/uae/restaurants/{area_id}/{slug}?cuisine=pizza&page={page}")
        raws.append(resp.content)
        data = _next_data(resp.text)["props"]["pageProps"]["data"]
        for v in data.get("vendors", []):
            for brand, pattern in BRAND_PATTERNS.items():
                if brand not in found and pattern.search(v.get("name") or ""):
                    found[brand] = v
        if len(found) == len(BRAND_PATTERNS) or not data.get("vendors"):
            break
        if page * int(data.get("size") or 15) >= int(data.get("totalVendors") or 0):
            break
        time.sleep(PAUSE_S)


def parse_menu(page_props: dict) -> tuple[list[MenuItem], list[Promotion]]:
    state = page_props["initialMenuState"]
    menu = state.get("menuData") or {}
    section_of: dict[int, str] = {}
    for cat in menu.get("categories", []):
        if cat.get("id", 0) < 0:          # "Picks for you" / "Offers" are virtual groupings
            continue
        for it in cat.get("items", []):
            section_of.setdefault(it["id"], cat.get("name"))
    items = []
    for it in menu.get("items", []):
        name = (it.get("name") or "").strip()
        old = it.get("oldPrice")
        price = money(it.get("price"))
        size = None
        if it.get("hasChoices") and not SIZE_IN_NAME.search(name):
            size = "Base option (size chosen at checkout)"
        if it.get("hasChoices") and not price:
            price = None   # a listed 0 means "priced by the option chosen", never free
        items.append(MenuItem(
            item_ref=str(it.get("id")), item_name=name,
            category=section_of.get(it.get("id")) or it.get("sectionName") or it.get("originalSection"),
            size_label=size, description=(it.get("description") or "").strip() or None,
            price=price, original_price=money(old) if old not in (None, -1) else None,
            image_url=(it.get("image") or None) and f"{it['image']}?width=480",
        ))
    promos = []
    for p in state.get("promotions") or []:
        title = p.get("title") or p.get("name") or p.get("description") or json.dumps(p)[:120]
        promos.append(Promotion(title=str(title), description=p.get("description"), promo_ref=str(p.get("id") or "")))
    # Items Talabat shows discounted are live offers on the platform. When most of
    # the menu is discounted it is one menu-wide offer, reported once.
    discounted = [i for i in items if i.original_price and i.price is not None and i.original_price > i.price]
    if items and len(discounted) >= 0.6 * len(items):
        pcts = sorted(round((1 - i.price / i.original_price) * 100) for i in discounted)
        pct = pcts[len(pcts) // 2]
        promos.append(Promotion(
            title=f"~{pct}% off {len(discounted)} of {len(items)} menu items",
            description=f"Discount range {pcts[0]}–{pcts[-1]}% (prices shown with original struck through).",
            discount_pct=float(pct)))
        discounted = []
    for i in discounted:
        promos.append(Promotion(
            title=f"{i.item_name}: AED {i.price:g} (was AED {i.original_price:g})",
            price=i.price, discount_amount=round(i.original_price - i.price, 2),
            discount_pct=round((1 - i.price / i.original_price) * 100, 1), promo_ref=i.item_ref,
            image_url=i.image_url,
        ))
    return items, promos


def needs_expansion(item: MenuItem) -> bool:
    if item.size_label != "Base option (size chosen at checkout)":
        return False
    kind, _ = classify_item(item.item_name, item.category, None)
    return kind == "pizza"


def _crust_label(choice_name: str) -> str:
    n = choice_name.casefold()
    for pattern, label in ((r"stuffed", "Stuffed Crust"), (r"\bchb\b|cheesy\s*bites", "Cheesy Bites"),
                           (r"italian", "Italian Crust"), (r"\bpan\b|^[sml]-p-", "Pan"),
                           (r"thin|^[sml]-t-", "Thin"), (r"hand\s*tossed", "Hand Tossed"),
                           (r"new\s*york", "New Yorker"), (r"double\s*melt", "Double Melt")):
        if re.search(pattern, n):
            return label
    return choice_name.strip()


def expand_choices(base: MenuItem, choices: list[dict]) -> list[MenuItem]:
    """One row per combination of required single-choice sections (size, crust)."""
    rows: list[MenuItem] = []

    def walk(sections: list[dict], price: float, old: Optional[float], labels: dict):
        required = [sec for sec in sections if (sec.get("minQuantity") or 0) >= 1]
        if not required:
            if len(rows) < MAX_COMBOS_PER_ITEM:
                rows.append(MenuItem(
                    item_ref=f"{base.item_ref}:{labels.get('ids', '')}", item_name=base.item_name,
                    category=base.category, description=base.description,
                    size_label=labels.get("size"), crust=labels.get("crust"), image_url=base.image_url,
                    price=round(price, 2), original_price=round(old, 2) if old is not None else None))
            return
        sec, rest = required[0], required[1:]
        section_name = (sec.get("sectionName") or "").casefold()
        options = sec.get("choices", [])
        is_size = "size" not in labels and ("size" in section_name or "variant" in section_name
                                            or any(normalize_size(c.get("name")) for c in options))
        is_crust = "crust" in section_name or "base" in section_name
        if not (is_size or is_crust) and options:
            # Any other mandatory pick (e.g. a deal's drink): the cheapest option is
            # the least a customer pays, and avoids multiplying combinations.
            options = [min(options, key=lambda c: money(c.get("price")) or 0.0)]
        for c in options:
            add = money(c.get("price")) or 0.0
            add_old = money(c.get("oldPrice")) if c.get("oldPrice") not in (None, -1) else None
            new_old = (old if old is not None else price) + (add_old if add_old is not None else add) \
                if (old is not None or add_old is not None) else None
            new_labels = dict(labels)
            if is_size:
                new_labels["size"] = c.get("name")
            elif is_crust:
                new_labels["crust"] = _crust_label(c.get("name") or "")
            new_labels["ids"] = f"{labels.get('ids', '')}.{c.get('id')}".lstrip(".")
            walk(rest + list(c.get("subCategories") or []), price + add, new_old, new_labels)

    walk(choices, base.price or 0.0, base.original_price, {})
    # Drop rows a customer could not actually order at that price (no size resolved).
    return [r for r in rows if r.size_label and (r.price or 0) > 0]


def collect(areas: list[dict]) -> Iterable[CollectionResult]:
    s = session()
    for area in areas:
        if area["name"] not in TALABAT_AREAS:
            continue
        area_id, slug = TALABAT_AREAS[area["name"]]
        listing_url = f"{BASE}/uae/restaurants/{area_id}/{slug}?cuisine=pizza"
        try:
            branches, listing_raw = find_branches(s, area_id, slug)
            listing_error: Optional[str] = None
            listing_status: Optional[int] = None
        except SourceBlocked as exc:
            branches, listing_raw, listing_error, listing_status = {}, [], str(exc), exc.status
        except Exception as exc:
            branches, listing_raw, listing_error, listing_status = {}, [], f"{type(exc).__name__}: {exc}", None
        for brand in BRAND_PATTERNS:
            result = CollectionResult(brand_code=brand, platform_code="talabat", area_name=area["name"],
                                      emirate_code=area["emirate"], source_url=listing_url)
            if listing_error:
                result.status = "blocked" if listing_status else "failed"
                result.http_status = listing_status
                result.error = f"Talabat area listing unavailable: {listing_error}"
                yield result
                continue
            vendor = branches.get(brand) or _last_known_branch(brand, area["name"])
            if not vendor:
                result.status = "failed"
                result.error = (f"Not found among Talabat's pizza restaurants delivering to {area['name']} "
                                f"(checked up to {MAX_LISTING_PAGES} listing pages).")
                yield result
                continue
            result.branch_name = vendor.get("branchName") or vendor.get("name")
            result.branch_ref = str(vendor.get("branchId"))
            menu_url = f"{BASE}/uae/restaurant/{vendor['branchId']}/{vendor['branchSlug']}?aid={area_id}"
            result.source_url = menu_url
            from_listing = brand in branches
            result.fees = None if not from_listing else Fees(
                delivery_fee=money(vendor.get("deliveryFee")),
                minimum_order=money(vendor.get("minimumOrderAmount")),
                delivery_eta=vendor.get("avgDeliveryTime"),
                notes="Talabat service fee is added at checkout and is not shown on public pages.",
            )
            card_offer = " ".join(t for t in (vendor.get("promotionText"), vendor.get("discountText")) if t)
            try:
                time.sleep(PAUSE_S)
                resp = _get(s, menu_url)
                result.http_status = resp.status_code
                result.raw = [json.dumps(vendor).encode(), resp.content]
                items, promos = parse_menu(_next_data(resp.text)["props"]["pageProps"])
                if card_offer:
                    promos.insert(0, Promotion(title=card_offer, description="Shown on the Talabat restaurant card"))
                result.items, result.promotions = items, promos
                expanded, notes = _expand_all(s, vendor["branchId"], items, menu_url)
                result.items = expanded
                if not from_listing:
                    notes = ("Not in today's shuffled area listing; menu re-read from the branch Talabat served "
                             "this area from last time. Delivery fee not shown off-listing. " + (notes or "")).strip()
                if notes:
                    result.error = notes
            except SourceBlocked as exc:
                result.status, result.http_status, result.error = "blocked", exc.status, str(exc)
            except Exception as exc:
                result.status, result.error = "failed", f"{type(exc).__name__}: {exc}"[:500]
            yield result


def _expand_all(s, branch_id, items: list[MenuItem], referer: str) -> tuple[list[MenuItem], Optional[str]]:
    out: list[MenuItem] = []
    expanded = failed = 0
    blocked = False
    for item in items:
        if blocked or not needs_expansion(item):
            out.append(item)
            continue
        try:
            time.sleep(CHOICE_PAUSE_S)
            resp = fetch(s, f"{BASE}/nextMenuBff/branch-menus/{branch_id}/items/{item.item_ref}/choices",
                         retries=1, timeout=30, headers={"Accept": "application/json", "Referer": referer})
            rows = expand_choices(item, resp.json().get("choices") or [])
        except SourceBlocked:
            blocked = True
            out.append(item)
            continue
        except Exception:
            rows = []
        if rows:
            out.extend(rows)
            expanded += 1
        else:
            failed += 1
            out.append(item)
    notes = []
    if blocked:
        notes.append("Talabat refused size/crust option requests part-way; remaining items keep their base price only.")
    if failed:
        notes.append(f"{failed} item(s) had no readable size options; base price kept.")
    return out, " ".join(notes) or None


def _last_known_branch(brand: str, area_name: str) -> Optional[dict]:
    """Branch Talabat served this area from in an earlier successful listing."""
    try:
        from src.live.store import _rows
        rows = _rows("SELECT branch_ref, branch_name, source_url FROM live_sources WHERE brand_code = ? "
                     "AND platform_code = 'talabat' AND area_name = ? AND branch_ref IS NOT NULL",
                     (brand, area_name))
    except Exception:
        return None
    if not rows or not rows[0]["source_url"]:
        return None
    m = re.search(r"/restaurant/(\d+)/([^?]+)", rows[0]["source_url"])
    if not m:
        return None
    return {"branchId": int(m.group(1)), "branchSlug": m.group(2), "branchName": rows[0]["branch_name"]}


def _listing_from_vendor(brand: str, v: dict, rank: int, total: int) -> Listing:
    minutes = v.get("deliveryTime")
    status = (v.get("deliverySchedule") or "").strip() or {0: "Open", 1: "Busy", 2: "Closed"}.get(v.get("statusCode"))
    offer = " ".join(t for t in (v.get("promotionText"), v.get("discountText")) if t) or None
    return Listing(
        brand_code=brand, vendor_name=(v.get("name") or "").strip(), branch_name=v.get("branchName"),
        branch_ref=str(v.get("branchId")) if v.get("branchId") else None, rank_position=rank, total_listed=total,
        rating=money(v.get("rate")), ratings_count=v.get("totalRatings"),
        delivery_fee=money(v.get("deliveryFee")), minimum_order=money(v.get("minimumOrderAmount")),
        delivery_eta=v.get("avgDeliveryTime"), delivery_minutes=minutes if isinstance(minutes, int) and minutes > 0 else None,
        open_status=status, offer_text=offer, sponsored=bool(v.get("isShopSponcered") or v.get("Sponsored")))


def collect_market(areas) -> Iterable[CollectionResult]:
    """Scan the pizza listing of every UAE market area once: where each tracked brand
    appears, its rating, delivery fee, minimum order, ETA, open status and offer text."""
    s = session()
    for area_id, slug, name, emirate in MARKET_AREAS:
        url = f"{BASE}/uae/restaurants/{area_id}/{slug}?cuisine=pizza"
        result = CollectionResult(brand_code="market", platform_code="talabat", area_name=name,
                                  emirate_code=emirate, source_url=url)
        found: dict[str, Listing] = {}
        try:
            total = 0
            for page in range(1, MARKET_MAX_PAGES + 1):
                resp = _get(s, f"{url}&page={page}")
                result.http_status = resp.status_code
                data = _next_data(resp.text)["props"]["pageProps"]["data"]
                total = int(data.get("totalVendors") or 0)
                size = int(data.get("size") or 15)
                for idx, v in enumerate(data.get("vendors", [])):
                    for brand, pattern in BRAND_PATTERNS.items():
                        if brand not in found and pattern.search(v.get("name") or ""):
                            found[brand] = _listing_from_vendor(brand, v, (page - 1) * size + idx + 1, total)
                if len(found) == len(BRAND_PATTERNS) or not data.get("vendors") or page * size >= total:
                    break
                time.sleep(PAUSE_S)
            result.listings = list(found.values())
            if not found:
                result.status, result.error = "partial", "No tracked pizza brand delivers to this area on Talabat."
        except SourceBlocked as exc:
            result.status, result.http_status, result.error = "blocked", exc.status, str(exc)
        except Exception as exc:
            result.status, result.error = "failed", f"{type(exc).__name__}: {exc}"[:500]
        yield result
        time.sleep(PAUSE_S)
