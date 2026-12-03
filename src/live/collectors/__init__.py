"""Collector registry. Each collector is ``collect(areas) -> Iterable[CollectionResult]``."""
from __future__ import annotations

import re
import time
from typing import Any, Optional

import requests

USER_AGENT = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
BLOCK_STATUSES = {401, 403, 407, 429, 451}


class SourceBlocked(Exception):
    """The platform refused automated access (bot wall, geo-block, rate limit)."""

    def __init__(self, status: Optional[int], message: str):
        super().__init__(message)
        self.status = status


def session() -> requests.Session:
    s = requests.Session()
    s.headers.update({"User-Agent": USER_AGENT, "Accept-Language": "en-AE,en;q=0.9"})
    return s


def fetch(s: requests.Session, url: str, *, method: str = "GET", retries: int = 2, timeout: int = 30,
          **kwargs: Any) -> requests.Response:
    """GET/POST with polite retry on transient errors; raises SourceBlocked on access refusal."""
    last_exc: Optional[Exception] = None
    for attempt in range(retries + 1):
        try:
            resp = s.request(method, url, timeout=timeout, **kwargs)
        except requests.RequestException as exc:
            last_exc = exc
            time.sleep(2 * (attempt + 1))
            continue
        if resp.status_code in BLOCK_STATUSES:
            raise SourceBlocked(resp.status_code, f"HTTP {resp.status_code} from {url.split('?')[0]}")
        if resp.status_code >= 500 and attempt < retries:
            time.sleep(2 * (attempt + 1))
            continue
        resp.raise_for_status()
        return resp
    raise last_exc or RuntimeError(f"Request failed: {url}")


def money(value: Any) -> Optional[float]:
    """Parse '29', 29, 'AED 29.00', '29.5 AED' -> float. None when absent."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        return round(float(value), 2)
    m = re.search(r"(\d+(?:[.,]\d{1,2})?)", str(value).replace(",", ""))
    return round(float(m.group(1)), 2) if m else None


COLLECTORS = [
    ("pizza_hut:direct", "pizzahut", "collect"),
    ("dominos:direct", "dominos", "collect"),
    ("papa_johns:direct", "papajohns", "collect"),
    ("freedom_pizza:direct", "freedom", "collect"),
    ("deliveroo", "aggregators", "collect_deliveroo"),
    ("talabat", "talabat", "collect"),
    ("talabat:market", "talabat", "collect_market"),
    ("careem", "aggregators", "collect_careem"),
    ("noon", "aggregators", "collect_noon"),
]


def registry():
    import importlib

    def lazy(module: str, func: str):
        def run(areas):
            return getattr(importlib.import_module(f"src.live.collectors.{module}"), func)(areas)
        return run

    return [(name, lazy(module, func)) for name, module, func in COLLECTORS]
