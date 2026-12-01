"""Domino's UAE — official ordering platform (dominos.ae runs on Domino's GOLO).

Per delivery area: locate the store that delivers there, then read that store's
full menu (every product/size/crust with its VAT-inclusive AED price), its live
coupons, its delivery-fee line item and its minimum order. Plain JSON; no login.
"""
from __future__ import annotations

import json
from typing import Iterable

from src.live.collectors import SourceBlocked, fetch, money, session
from src.live.store import CollectionResult, Fees, MenuItem, Promotion

BASE = "https://order.golo03.dominos.com"
HEADERS = {"DPZ-Market": "UAE", "DPZ-Language": "en", "Accept": "application/json"}
LOCATOR_ACCEPT = "application/vnd.com.dominos.ecommerce.store-locator.response+json;version=1.2"
FEE_CODES = {"AGDLFEE"}            # delivery fee line item
NON_MENU_PREFIXES = ("SRV",)       # e.g. SRVTLBT = Talabat-only service fee


def _categories(menu: dict) -> dict[str, str]:
    out: dict[str, str] = {}

    def walk(cat: dict, parent: str = "") -> None:
        name = cat.get("Name") or parent
        for code in cat.get("Products", []):
            out.setdefault(code, name)
        for sub in cat.get("Categories", []):
            walk(sub, name if parent == "" and not cat.get("Products") else name)

    for top in menu.get("Categorization", {}).get("Food", {}).get("Categories", []):
        walk(top)
    return out


def parse_menu(menu: dict) -> tuple[list[MenuItem], list[Promotion], Fees]:
    cats = _categories(menu)
    sizes = menu.get("Sizes", {})
    flavors = menu.get("Flavors", {})
    products = menu.get("Products", {})
    items: list[MenuItem] = []
    fees = Fees()
    for code, v in menu.get("Variants", {}).items():
        if code in FEE_CODES:
            fees.delivery_fee = money(v.get("Price"))
            continue
        if code.startswith(NON_MENU_PREFIXES):
            continue
        product = products.get(v.get("ProductCode"), {})
        if not product:
            continue
        ptype = product.get("ProductType", "")
        size = sizes.get(ptype, {}).get(v.get("SizeCode") or "", {}).get("Name")
        if v.get("SizeCode") == "XL" and size and "xl" not in size.casefold():
            size = f"{size} (XL)"
        crust = flavors.get(ptype, {}).get(v.get("FlavorCode") or "", {}).get("Name") if ptype == "Pizza" else None
        items.append(MenuItem(
            item_ref=code,
            item_name=product.get("Name") or v.get("Name"),
            category=cats.get(product.get("Code"), ptype),
            size_label=size,
            crust=crust,
            description=product.get("Description"),
            price=money(v.get("Price")),
            kind_hint={"Pizza": "pizza", "Wings": "side", "Bread": "side", "Sides": "side",
                       "Dessert": "dessert", "Drinks": "drink", "Pasta": "side"}.get(ptype),
        ))
    promos = []
    for c in menu.get("Coupons", {}).values():
        tags = c.get("Tags", {}) or {}
        name = (c.get("Name") or "").replace("|", " ").strip()
        desc = (c.get("Description") or "").replace("|", " ").strip()
        extra = []
        if tags.get("Days"):
            extra.append(f"Days: {tags['Days']}")
        if tags.get("ValidServiceMethods"):
            extra.append("For: " + "/".join(tags["ValidServiceMethods"]))
        promos.append(Promotion(
            promo_ref=c.get("Code"), promo_code=c.get("Code"), title=name or c.get("Code"),
            description="; ".join([d for d in [desc if desc != name else "", *extra] if d]) or None,
            price=money(c.get("Price")), valid_until=tags.get("ExpiresOn"),
        ))
    return items, promos, fees


def collect(areas: list[dict]) -> Iterable[CollectionResult]:
    s = session()
    s.headers.update(HEADERS)
    for area in areas:
        result = CollectionResult(brand_code="dominos", platform_code="direct", area_name=area["name"],
                                  emirate_code=area["emirate"])
        try:
            loc = fetch(s, f"{BASE}/store-locator-international/locate/store",
                        params={"regionCode": "AE", "latitude": area["lat"], "longitude": area["lng"],
                                "type": "Delivery"},
                        headers={"Accept": LOCATOR_ACCEPT})
            stores = loc.json().get("Stores", [])
            store = next((x for x in stores if x.get("IsDeliveryStore")), None)
            if not store:
                result.status, result.error = "failed", "Domino's reports no store delivering to this area."
                result.raw.append(loc.content)
                yield result
                continue
            sid = store["StoreID"]
            result.branch_ref = str(sid)
            result.branch_name = (store.get("LanguageTranslations", {}).get("en", {}).get("StoreName")
                                  or store.get("StoreName"))
            profile_resp = fetch(s, f"{BASE}/power/store/{sid}/profile")
            menu_resp = fetch(s, f"{BASE}/power/store/{sid}/menu", params={"lang": "en", "structured": "true"},
                              timeout=60)
            result.http_status = menu_resp.status_code
            result.source_url = f"https://www.dominos.ae/en/pages/order/#!/locations/search/ (store {sid})"
            profile = profile_resp.json()
            items, promos, fees = parse_menu(menu_resp.json())
            fees.minimum_order = money(profile.get("MinimumDeliveryOrderAmount"))
            wait = (store.get("ServiceMethodEstimatedWaitMinutes") or {}).get("Delivery")
            if wait:
                fees.delivery_eta = f"{wait.get('Min')}-{wait.get('Max')} min" if isinstance(wait, dict) else str(wait)
            if not profile.get("IsOnlineNow", True):
                fees.notes = "Store was not taking online orders at collection time."
            result.items, result.promotions, result.fees = items, promos, fees
            result.raw += [loc.content, profile_resp.content, menu_resp.content]
        except SourceBlocked as exc:
            result.status, result.http_status, result.error = "blocked", exc.status, str(exc)
        except Exception as exc:
            result.status, result.error = "failed", f"{type(exc).__name__}: {exc}"[:500]
        yield result
