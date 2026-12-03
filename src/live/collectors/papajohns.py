"""Papa John's UAE — official online ordering (order.papajohns.ae).

Per delivery area: find the outlet whose delivery polygon contains the area,
then read that outlet's full delivery menu (one item per size, AED, VAT
inclusive). Deals are the items in the deal categories. Minimum order comes
from the outlet's delivery district; the delivery fee is read from the brand's
own FAQ page on each run (the ordering API only prices it inside a cart).
"""
from __future__ import annotations

import re
from typing import Iterable, Optional

from src.live.collectors import fetch, money, session
from src.live.store import CollectionResult, Fees, MenuItem, Promotion

BASE = "https://order.papajohns.ae"
FAQ_URL = "https://www.papajohns.ae/faq"
HEADERS = {"Origin": BASE, "Referer": BASE + "/papajohns/", "Content-Type": "application/json"}
DEAL_CATEGORY = re.compile(r"deal|hit a six|offer|meal", re.I)
SIZE_SUFFIX = re.compile(r'\s-\s*((?:Small|Medium|Large|X-?Large)\s*\d*\s*["”]?|\d+\s*pcs)\s*$', re.I)
KIND_BY_CATEGORY = [
    (re.compile(r"pizza|ranch|cheddar burger|croissant", re.I), "pizza"),
    (re.compile(r"starter|wing|papadia|sandwich|salad|pasta|lasagna|extra", re.I), "side"),
    (re.compile(r"dessert", re.I), "dessert"),
    (re.compile(r"drink", re.I), "drink"),
]


def _inside(lat: float, lng: float, poly: list[dict]) -> bool:
    inside = False
    j = len(poly) - 1
    for i in range(len(poly)):
        yi, xi = poly[i]["lat"], poly[i]["lng"]
        yj, xj = poly[j]["lat"], poly[j]["lng"]
        if (yi > lat) != (yj > lat) and lng < (xj - xi) * (lat - yi) / ((yj - yi) or 1e-12) + xi:
            inside = not inside
        j = i
    return inside


def find_outlet(outlets: list[dict], lat: float, lng: float) -> tuple[Optional[dict], Optional[dict]]:
    for o in outlets:
        if o.get("hidden") or not o.get("public") or o.get("closed"):
            continue
        for d in o.get("deliveries") or []:
            for district in d.get("districts") or []:
                if not district.get("hidden") and district.get("points") and _inside(lat, lng, district["points"]):
                    return o, district
    return None, None


def parse_menu(menu: dict) -> tuple[list[MenuItem], list[Promotion]]:
    top_of: dict = {}

    def walk(cat: dict, top: str) -> None:
        top_of[cat["id"]] = top
        for sub in cat.get("categories_arr") or []:
            walk(sub, top)

    for cat in menu.get("categories", []):
        if cat.get("visible", True):
            walk(cat, cat["label"]["en"])
    items, promos = [], []
    for it in menu.get("items", []):
        tops = [top_of[c["id"]] for c in it.get("categories", []) if c["id"] in top_of]
        if not tops:
            continue  # hidden deal components, loyalty rewards
        category = tops[0]
        name = re.sub(r"\s+", " ", it["label"]["en"]).strip()
        m = SIZE_SUFFIX.search(name)
        size = m.group(1).strip() if m else None
        base_name = SIZE_SUFFIX.sub("", name).strip() if m else name
        desc = re.sub(r"<[^>]+>", " ", (it.get("desc") or {}).get("en", "") or "")
        desc = re.sub(r"\s+", " ", desc).strip() or None
        price = money(it.get("price"))
        image = it.get("preview_3_2") or it.get("preview")
        image = f"{BASE}{image}" if image and image.startswith("/") else image
        if DEAL_CATEGORY.search(category):
            promos.append(Promotion(title=name, description=desc, price=price, promo_ref=str(it["id"]),
                                    image_url=image))
        kind = next((k for pattern, k in KIND_BY_CATEGORY if pattern.search(category)), None)
        items.append(MenuItem(item_ref=str(it["id"]), item_name=base_name, category=category, size_label=size,
                              description=desc, price=price, is_available=it.get("item_status") == 2,
                              image_url=image,
                              kind_hint=None if DEAL_CATEGORY.search(category) else kind))
    return items, promos


def delivery_fee_from_faq(html: str) -> Optional[float]:
    text = re.sub(r"<[^>]+>", " ", html)
    m = re.search(r"cost\s+(?:for|of)\s+delivery\s+is\s+(?:AED\s*)?(\d+(?:\.\d+)?)", text, re.I)
    return float(m.group(1)) if m else None


def collect(areas: list[dict]) -> Iterable[CollectionResult]:
    s = session()
    s.headers.update(HEADERS)
    try:
        outlets_resp = fetch(s, f"{BASE}/api/outlet/list/", timeout=90)
        outlets = outlets_resp.json()["list"]
        setup_error = None
    except Exception as exc:
        outlets, setup_error = [], f"Outlet list unavailable: {type(exc).__name__}: {exc}"[:500]
    try:
        faq_fee = delivery_fee_from_faq(fetch(s, FAQ_URL, timeout=40).text)
    except Exception:
        faq_fee = None
    for area in areas:
        result = CollectionResult(brand_code="papa_johns", platform_code="direct", area_name=area["name"],
                                  emirate_code=area["emirate"], source_url=BASE + "/papajohns/")
        if setup_error:
            result.status, result.error = "failed", setup_error
            yield result
            continue
        outlet, district = find_outlet(outlets, area["lat"], area["lng"])
        if not outlet:
            result.status, result.error = "failed", "No Papa John's outlet delivery zone covers this area."
            yield result
            continue
        result.branch_ref = str(outlet["id"])
        result.branch_name = outlet["name"].get("en")
        try:
            resp = fetch(s, f"{BASE}/api/item/menu/", method="POST", timeout=120,
                         json={"process_id": "198", "order_type": 0, "outlet_id": outlet["id"], "lazy_loading": 0})
            result.http_status = resp.status_code
            result.items, result.promotions = parse_menu(resp.json())
            result.fees = Fees(
                delivery_fee=faq_fee, minimum_order=money(district.get("min_sum")),
                delivery_eta=f"{district.get('del_time')} min" if district.get("del_time") else None,
                notes=("Delivery fee as stated on papajohns.ae/faq at collection time."
                       if faq_fee is not None else "Delivery fee not stated on papajohns.ae/faq at collection time."),
            )
            result.raw = [resp.content]
        except Exception as exc:
            result.status, result.error = "failed", f"{type(exc).__name__}: {exc}"[:500]
        yield result
