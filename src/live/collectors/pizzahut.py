"""Pizza Hut UAE — official ordering site (https://uae.pizzahut.me).

As of 30 Nov 2026 the official site answers HTTP 403 (Azure Application
Gateway) to every request from outside the UAE — Australian, US and
Internet-Archive crawlers alike. It is not bypassed. This collector checks it
on every run and records the exact response, so the refresh log shows when (if
ever) it becomes reachable from the scheduler. Pizza Hut's live prices, fees
and offers are collected from Talabat (src/live/collectors/talabat.py).

The old pizzahut-me.com "fullmenu" catalog is NOT used: it dates from 2015 and
its prices are roughly a third below Pizza Hut's real current prices.
"""
from __future__ import annotations

from typing import Iterable

from src.live.collectors import SourceBlocked, fetch, session
from src.live.store import CollectionResult

OFFICIAL_URL = "https://uae.pizzahut.me/en/home"


def collect(areas: list[dict]) -> Iterable[CollectionResult]:
    result = CollectionResult(brand_code="pizza_hut", platform_code="direct", area_name="Dubai",
                              source_url=OFFICIAL_URL)
    try:
        resp = fetch(session(), OFFICIAL_URL, retries=0, timeout=40)
        result.http_status = resp.status_code
        result.status = "partial"
        result.error = ("Official site answered HTTP 200 from this runner. Its menu API needs a parser built "
                        "against a live response; raw page retained.")
        result.raw = [resp.content]
    except SourceBlocked as exc:
        result.status, result.http_status = "blocked", exc.status
        result.error = ("uae.pizzahut.me refuses requests from outside the UAE "
                        f"({exc}). Pizza Hut prices, fees and offers are taken from Talabat instead.")
    except Exception as exc:
        result.status, result.error = "blocked", f"uae.pizzahut.me unreachable ({type(exc).__name__})."
    yield result
