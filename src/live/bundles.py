"""Bundle value: what a multi-pizza offer costs per pizza, read from the offer's own title and description.

The contents of an offer are only ever read from its text. If the text does not state how many pizzas
it includes, the offer is listed as unreadable instead of being guessed."""
from __future__ import annotations

import re
from typing import Optional

import pandas as pd

from src.live.analysis import is_minor_offer

WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}


def _num(tok: str) -> int:
    t = tok.lower()
    return WORDS.get(t) or int(t)
_N = r"(\d+|one|two|three|four|five|six)"
_SIZE = r"(small|medium|large|xl|personal)"
_COUNT_SIZE = re.compile(rf"\b{_N}\s+(?:x\s*)?{_SIZE}\b", re.I)               # "2 large", "3 medium pizzas"
_COUNT_PIZZA = re.compile(rf"\b{_N}\s+(?:[\w'-]+\s+){{0,2}}pizzas?\b", re.I)    # "2 pizzas", "3 hand tossed pizzas"
_ONE = re.compile(rf"\b{_SIZE}\s+(?:[\w'-]+\s+){{0,3}}pizza\b", re.I)         # "medium hand tossed pizza"
_BOGO = re.compile(r"\bbogo\b|buy\s*(?:1|one)\s*,?\s*get\s*(?:1|one)|1\s*\+\s*1|(?:2nd|second)\s+pizza[^.]{0,20}free", re.I)
_EACH = re.compile(r"\beach\b|\bper pizza\b|\bwhen you buy\b", re.I)
_SIDES = re.compile(r"wedges|wings|bread|sides?|dips?|pasta|salad|fries|garlic|dessert|twist|kickers|nuggets", re.I)
_DRINK = re.compile(r"drinks?|pepsi|cola|soda|\bcans?\b|bottle|litre|\bl\b", re.I)


def parse_bundle(name: str, desc: Optional[str] = None) -> Optional[dict]:
    text = f"{name or ''}. {desc or ''}"
    m = _COUNT_SIZE.search(text)
    if m:
        n, size = _num(m.group(1)), m.group(2).lower()
    else:
        m = _COUNT_PIZZA.search(text)
        if m:
            n = _num(m.group(1))
            sm = re.search(_SIZE, text, re.I)
            size = sm.group(1).lower() if sm else None
        else:
            m = _ONE.search(text)
            if not m:
                return None
            n, size = 1, m.group(1).lower()
    if n == 1 and _BOGO.search(text):      # buy one, get one free: two pizzas for the price
        n = 2
    if not 1 <= n <= 8:      # "10 large wings" and similar are not pizza counts
        return None
    extras = [x for x, rx in (("sides", _SIDES), ("drink", _DRINK)) if rx.search(text)]
    return {"pizzas": n, "size": size or "not stated", "per_each": bool(_EACH.search(text)),
            "extras": " + ".join(extras) if extras else "pizza only"}


def bundle_table(promos: pd.DataFrame, menu: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return (readable bundles with AED per pizza, offers whose contents could not be read)."""
    rows = []
    if not promos.empty:
        for r in promos.itertuples():
            rows.append((r.Brand, r.Platform, re.sub(r":\s*AED.*$", "", r.title or "").strip(), r.description if isinstance(r.description, str) else "",
                         r.price if pd.notna(r.price) else None, "Offer"))
    if not menu.empty:
        d = menu[(menu["kind"] == "deal") & menu["price"].notna()]
        for r in d.itertuples():
            rows.append((r.Brand, r.Platform, r.item_name, r.description if isinstance(r.description, str) else "", r.price, "Menu deal"))
    ok, bad = [], []
    seen = set()
    for brand, plat, name, desc, price, src in rows:
        key = (brand, plat, name, price)
        if key in seen or price is None or not name:
            continue
        if re.search(r"\(was\b", f"{name} {desc}", re.I) or is_minor_offer(name):   # a single item on discount, not a bundle
            continue
        seen.add(key)
        p = parse_bundle(name, desc)
        if p is None:
            bad.append({"Brand": brand, "Platform": plat, "Offer": name, "Price": price, "Why": "Pizza count not stated in the offer text"})
            continue
        per = price if p["per_each"] else price / p["pizzas"]
        ok.append({"Brand": brand, "Platform": plat, "Offer": name[:90], "Price": price, "Pizzas": p["pizzas"], "Size": p["size"],
                   "Extras": p["extras"], "AED per pizza": round(per, 2), "Price is per pizza": p["per_each"], "From": src})
    return pd.DataFrame(ok), pd.DataFrame(bad)
