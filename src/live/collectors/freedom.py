"""Freedom Pizza — official online ordering (Locale, on the Ordering.co platform).

One request per delivery area returns the branch, whether it delivers to that
point, delivery fee, service fee, minimum order, and the full menu. Pizza sizes
are the menu categories ("Large Pizza - 13\"" etc.). Combos are the brand's
deals; items flagged ``in_offer`` carry an offer price.
"""
from __future__ import annotations

import re
from typing import Iterable

from src.live.collectors import fetch, money, session
from src.live.store import CollectionResult, Fees, MenuItem, Promotion

API = "https://api.orderingplus.com/v400/en/krushbrands"
STORE_SLUG = "freedom_pizza_jlt"
PUBLIC_URL = f"https://app.locale.ae/store/{STORE_SLUG}"
HEADERS = {"Origin": "https://app.locale.ae", "Referer": "https://app.locale.ae/", "Accept": "application/json"}
FIELDS = ("id,name,slug,open,address,schedule,service_fee,delivery_price,delivery_time,minimum,"
          "valid_service,distance,products")
SIZE_CATEGORY = re.compile(r'^(XL|Large|Medium|Small)\s+Pizza\s*-\s*(\d+)\s*"?', re.I)


def parse_business(biz: dict) -> tuple[list[MenuItem], list[Promotion]]:
    items, promos = [], []
    for cat in biz.get("categories", []):
        cname = cat.get("name") or ""
        size_m = SIZE_CATEGORY.match(cname)
        is_combo = bool(re.search(r"combo|deal|offer", cname, re.I))
        for p in cat.get("products", []):
            if not p.get("enabled") or p.get("is_hidden"):
                continue
            price = money(p.get("price"))
            offer = money(p.get("offer_price")) if p.get("in_offer") else None
            desc = (p.get("description") or "").strip() or None
            image = p.get("images") if isinstance(p.get("images"), str) else None
            items.append(MenuItem(
                image_url=image,
                item_ref=str(p.get("id")), item_name=p.get("name", "").strip(),
                category="Pizza" if size_m else cname,
                size_label=f'{size_m.group(1).title()} {size_m.group(2)}"' if size_m else None,
                description=desc, price=offer if offer is not None else price,
                original_price=price if offer is not None else None,
                is_available=p.get("snooze_until") in (None, ""),
                kind_hint="pizza" if size_m else None,
            ))
            if is_combo:
                promos.append(Promotion(title=p.get("name", "").strip(), description=desc, price=price,
                                        promo_ref=str(p.get("id")), image_url=image))
            elif offer is not None and price and offer < price:
                promos.append(Promotion(title=f"{p.get('name')}: AED {offer:g} (was AED {price:g})", price=offer,
                                        discount_amount=round(price - offer, 2), promo_ref=str(p.get("id")),
                                        image_url=image))
    return items, promos


def collect(areas: list[dict]) -> Iterable[CollectionResult]:
    s = session()
    s.headers.update(HEADERS)
    for area in areas:
        result = CollectionResult(brand_code="freedom_pizza", platform_code="direct", area_name=area["name"],
                                  emirate_code=area["emirate"], source_url=PUBLIC_URL)
        try:
            resp = fetch(s, f"{API}/business/{STORE_SLUG}", timeout=90, params={
                "version": "v2", "type": 1, "location": f"{area['lat']},{area['lng']}", "params": FIELDS})
            result.http_status = resp.status_code
            body = resp.json()
            if body.get("error"):
                raise RuntimeError(str(body.get("result"))[:300])
            biz = body["result"]
            result.branch_name = biz.get("name")
            result.branch_ref = str(biz.get("id"))
            result.raw = [resp.content]
            if not biz.get("valid_service"):
                result.status = "failed"
                dist = biz.get("distance")
                result.error = (f"Freedom Pizza does not deliver to {area['name']} "
                                f"(nearest branch {dist:.0f} km away)." if isinstance(dist, (int, float))
                                else f"Freedom Pizza does not deliver to {area['name']}.")
                yield result
                continue
            result.items, result.promotions = parse_business(biz)
            service = money(biz.get("service_fee"))
            result.fees = Fees(delivery_fee=money(biz.get("delivery_price")),
                               service_fee_pct=service if service else None,
                               service_fee=0.0 if service == 0 else None,
                               minimum_order=money(biz.get("minimum")),
                               delivery_eta=biz.get("delivery_time"))
        except Exception as exc:
            result.status, result.error = "failed", f"{type(exc).__name__}: {exc}"[:500]
        yield result
