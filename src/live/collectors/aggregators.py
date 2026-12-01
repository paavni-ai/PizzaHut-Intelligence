"""Delivery-app checks for Deliveroo, Careem Food and Noon Food (Talabat has its own collector).

As of 30 Nov 2026 every restaurant menu page on these platforms sits behind
Cloudflare / Akamai bot management that refuses automated clients (scripts and
headless browsers alike). The project rules forbid working around bot walls, so
these collectors probe the real menu page each day and record the exact
response. The refresh log therefore shows "blocked (HTTP 403)" with a date
instead of silently showing nothing — and if a platform ever serves the page,
the run is recorded as reachable so a parser can be added against a real page.
"""
from __future__ import annotations

from typing import Iterable

from src.live.collectors import SourceBlocked, fetch, session
from src.live.store import CollectionResult

BRANDS = ("pizza_hut", "dominos", "papa_johns", "freedom_pizza")

# Restaurant pages found via each platform's public brand page.
DELIVEROO_MENUS = {
    "pizza_hut": "https://deliveroo.ae/en/menu/dubai/motor-city/pizza-hut-sc",
    "dominos": "https://deliveroo.ae/en/menu/sharjah/al-rahmaniya-south/dominos-rahmaniyah",
    "papa_johns": "https://deliveroo.ae/en/menu/dubai/al-warqaa/papa-johns-marina",
    "freedom_pizza": "https://deliveroo.ae/en/menu/dubai/dafza/freedom-pizza-barsha",
}
PLATFORM_URLS = {
    "careem": {b: "https://www.careem.com/en-AE/food/" for b in BRANDS},
    "noon": {b: "https://food.noon.com/" for b in BRANDS},
}


def _probe(platform: str, brand: str, url: str) -> CollectionResult:
    result = CollectionResult(brand_code=brand, platform_code=platform, area_name="Dubai", source_url=url)
    try:
        resp = fetch(session(), url, retries=0, timeout=40)
    except SourceBlocked as exc:
        result.status, result.http_status = "blocked", exc.status
        result.error = (f"{platform.title()} refused automated access ({exc}). Bot protection is not bypassed "
                        "per project rules; no prices, fees or offers could be read.")
        return result
    except Exception as exc:
        result.status = "blocked"
        result.error = f"{platform.title()} connection refused/reset ({type(exc).__name__}); treated as blocked."
        return result
    result.http_status = resp.status_code
    result.status = "partial"
    result.error = ("Page was served (HTTP 200) but no parser exists yet for this platform's menu payload; "
                    "raw response retained for building one.")
    result.raw.append(resp.content)
    return result


def _collect(platform: str, urls: dict[str, str]) -> Iterable[CollectionResult]:
    seen: set[str] = set()
    for brand, url in urls.items():
        # Careem/Noon share one entry URL; one probe tells us the platform state.
        if url in seen:
            prior = next(r for r in _cache if r.source_url == url)
            yield CollectionResult(brand_code=brand, platform_code=platform, area_name="Dubai", source_url=url,
                                   status=prior.status, http_status=prior.http_status, error=prior.error)
            continue
        seen.add(url)
        r = _probe(platform, brand, url)
        _cache.append(r)
        yield r


_cache: list[CollectionResult] = []


def collect_deliveroo(areas) -> Iterable[CollectionResult]:
    return _collect("deliveroo", DELIVEROO_MENUS)


def collect_careem(areas) -> Iterable[CollectionResult]:
    return _collect("careem", PLATFORM_URLS["careem"])


def collect_noon(areas) -> Iterable[CollectionResult]:
    return _collect("noon", PLATFORM_URLS["noon"])
