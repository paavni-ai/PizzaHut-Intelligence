"""Deterministic cross-brand item matching.

Each collected item gets a ``kind`` and, when its recipe and size are
recognisable, a ``compare_key`` such as ``pizza|pepperoni|large``. Items whose
recipe is not in the rules below keep ``compare_key = None``: they appear in the
full menu views but are never forced into a cross-brand comparison.
"""
from __future__ import annotations

import re
from typing import Optional

# Ordered: first match wins, so more specific recipes come first.
PIZZA_RECIPES: list[tuple[str, str]] = [
    ("chicken_super_supreme", r"chicken\s+super\s+supreme"),
    ("super_supreme", r"super\s+supreme"),
    ("chicken_supreme", r"chicken\s+supreme"),
    ("veggie", r"\bveg(gie|etarian|i|an)?\b|garden"),
    ("supreme", r"\bsupreme\b|deluxe|extravaganza|the\s+works|all\s+the\s+meats?"),
    ("bbq_chicken", r"(bbq|barbe?cue)\s*chicken|chicken\s*(bbq|barbe?cue)"),
    ("chicken_ranch", r"chicken\s+ranch|ranch\s+chicken"),
    ("chicken_tikka", r"chicken\s+tikka"),
    ("chicken_fajita", r"fajita"),
    ("buffalo_chicken", r"buffalo"),
    ("chicken_shawarma", r"shawarma"),
    ("chicken_lovers", r"chicken\s+lovers?|chicken\s+feast|chicken\s+mania"),
    ("meat_lovers", r"meat\s+lovers?|meaty|meatzza|meat\s+feast|meat\s+mania"),
    ("pepperoni", r"pepperoni"),
    ("hawaiian", r"hawaii|pineapple"),
    ("four_cheese", r"(4|four)\s+cheese|cheese\s+lovers?|cheesy\s+bites?|quattro\s+formaggi|extravaganzza\s+cheese"),
    ("margherita", r"margh?err?ita|margarita|classic\s+cheese|^\s*cheese(\s+pizza)?\s*$"),
]

SIDE_RECIPES: list[tuple[str, str]] = [
    ("garlic_bread", r"garlic\s+bread|garlic\s+knots?|garlic\s+twists?"),
    ("chicken_wings", r"\bwings?\b"),
    ("potato_wedges", r"wedges"),
    ("fries", r"\bfries\b"),
    ("chicken_strips", r"strips|tenders|nuggets|bites"),
    ("cheese_bread", r"cheesy\s+bread|cheese\s+sticks?|bread\s*sticks?"),
]
DESSERT_RECIPES: list[tuple[str, str]] = [
    ("lava_cake", r"lava|molten|choco(late)?\s+volcano"),
    ("brownie", r"brownie"),
    ("cinnamon", r"cinnamon|cinna"),
    ("cookie", r"cookie"),
]

SIZE_PATTERNS: list[tuple[str, str]] = [
    ("xlarge", r"x[\s-]*large|\bxl\b|extra\s+large|jumbo"),
    ("large", r"\blarge\b"),
    ("medium", r"\bmedium\b|\bmed\b|regular"),
    ("small", r"\bsmall\b"),
    ("personal", r"personal|individual|\bmini\b"),
]

_DEAL = re.compile(r"\b(deals?|combos?|box|meals?|bundles?|offers?|for\s+aed|buy\s+\d|\d\s*\+\s*\d|duo|trio|party|solo|my\s*box)\b", re.I)
_DRINK = re.compile(r"\b(pepsi|coca|cola|coke|7\s*up|sprite|fanta|mirinda|water|juice|soft\s*drinks?|mountain\s+dew|diet|drinks?|beverages?|laban)\b", re.I)
_DESSERT_CAT = re.compile(r"dessert|sweet", re.I)
_SIDE_CAT = re.compile(r"side|starter|appeti|snack|wing|bread|salad|pasta", re.I)
_PIZZA_CAT = re.compile(r"pizza", re.I)
# A recipe with an extra signature flavour is a different product from the
# plain recipe (e.g. "Hot Honey Pepperoni" vs "Pepperoni"); never pair those.
_MODIFIERS = re.compile(r"hot\s+honey|jalape|dynamite|spicy|\bhot\b|mexican|tex\s*mex|philly|stuffed|"
                        r"cheesy\s+crust|crunchy\s+fold|truffle|tandoori|sriracha|peri|ranch\s+dynamite|"
                        r"\bdouble\b|\btriple\b|\bwith\b|\bnew\b", re.I)


def _first(rules: list[tuple[str, str]], text: str) -> Optional[str]:
    for key, pattern in rules:
        if re.search(pattern, text, re.I):
            return key
    return None


_SINGLE_LETTER_SIZES = {"s": "small", "m": "medium", "l": "large", "xl": "xlarge"}


def normalize_size(size_label: Optional[str], name: str = "") -> Optional[str]:
    label = (size_label or "").strip()
    # Single-letter codes are trusted only as a whole size label, never inside
    # an item name ("Papa John's" must not read as size S).
    if label.casefold() in _SINGLE_LETTER_SIZES:
        return _SINGLE_LETTER_SIZES[label.casefold()]
    for text in (label, name or ""):
        found = _first(SIZE_PATTERNS, text)
        if found:
            return found
    return None


def classify_item(name: str, category: Optional[str], size_label: Optional[str],
                  brand_code: str = "", kind_hint: Optional[str] = None) -> tuple[str, Optional[str]]:
    """Return (kind, compare_key). ``kind_hint`` is the platform's own product type, when it gives one."""
    name = name or ""
    cat = category or ""
    text = f"{name} {cat}"

    if _DRINK.search(name) or re.search(r"drink|beverage", cat, re.I):
        return "drink", None
    if _DEAL.search(name) or re.search(r"deal|combo|offer|meal|box|bundle|solo", cat, re.I) or re.fullmatch(r"\s*box\s*", size_label or "", re.I):
        return "deal", None
    if _DESSERT_CAT.search(cat) or _first(DESSERT_RECIPES, name):
        recipe = _first(DESSERT_RECIPES, name)
        return "dessert", f"dessert|{recipe}" if recipe else None

    is_pizza = bool(kind_hint == "pizza" or _PIZZA_CAT.search(cat) or re.search(r"pizza", name, re.I))
    side_recipe = _first(SIDE_RECIPES, name)
    if side_recipe and not is_pizza:
        return "side", f"side|{side_recipe}"
    if (kind_hint == "side" or _SIDE_CAT.search(cat)) and not is_pizza:
        return "side", None

    recipe = _first(PIZZA_RECIPES, name)
    if is_pizza or recipe:
        size = normalize_size(size_label, name)
        if recipe and size and not _MODIFIERS.search(name):
            return "pizza", f"pizza|{recipe}|{size}"
        return "pizza", None
    return "other", None


def describe_key(compare_key: str) -> str:
    parts = compare_key.split("|")
    labels = [p.replace("_", " ").title().replace("Bbq", "BBQ") for p in parts[1:]]
    if parts[0] == "pizza" and len(labels) == 2:
        size = {"Xlarge": "XL"}.get(labels[1], labels[1])
        return f"{labels[0]} pizza — {size}"
    return " ".join(labels)
