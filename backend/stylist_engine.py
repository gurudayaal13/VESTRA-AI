"""Deterministic wardrobe recommendation rules for the AI Stylist studio."""

from itertools import product
from typing import Any, Iterable


OCCASION_WEIGHTS: dict[str, dict[str, int]] = {
    "everyday": {"top": 3, "bottom": 3, "dress": 3, "footwear": 3, "outerwear": 2, "accessory": 1},
    "work": {"top": 4, "bottom": 4, "dress": 4, "outerwear": 3, "footwear": 2, "accessory": 1},
    "evening": {"top": 3, "bottom": 3, "dress": 4, "outerwear": 3, "footwear": 2, "accessory": 3},
    "weekend": {"top": 3, "bottom": 3, "dress": 3, "footwear": 3, "outerwear": 2, "accessory": 2},
    "travel": {"top": 3, "bottom": 3, "dress": 3, "footwear": 4, "outerwear": 3, "accessory": 2},
}

STYLE_WEIGHTS: dict[str, dict[str, int]] = {
    "minimal": {"top": 3, "bottom": 3, "dress": 3, "outerwear": 2, "footwear": 2, "accessory": 0},
    "classic": {"top": 3, "bottom": 3, "dress": 3, "outerwear": 3, "footwear": 2, "accessory": 1},
    "relaxed": {"top": 3, "bottom": 2, "dress": 2, "outerwear": 2, "footwear": 3, "accessory": 1},
    "statement": {"top": 2, "bottom": 2, "dress": 3, "outerwear": 3, "footwear": 2, "accessory": 3},
    "romantic": {"top": 3, "bottom": 2, "dress": 4, "outerwear": 2, "footwear": 2, "accessory": 3},
}

STYLE_PALETTES: dict[str, set[str]] = {
    "minimal": {"neutral", "monochrome"},
    "classic": {"neutral", "cool"},
    "relaxed": {"cool", "neutral"},
    "statement": {"warm", "contrast"},
    "romantic": {"warm", "cool"},
}

COLOR_GROUPS: dict[str, set[str]] = {
    "neutral": {"black", "white", "cream", "ivory", "beige", "grey", "gray", "brown", "tan", "camel", "navy"},
    "warm": {"red", "orange", "yellow", "rust", "terracotta", "coral", "pink", "burgundy", "maroon", "brown", "camel"},
    "cool": {"blue", "green", "teal", "purple", "violet", "lavender", "lilac", "grey", "gray", "navy"},
}


def _normalise(value: str) -> str:
    return value.strip().lower()


def category_key(value: str) -> str:
    """Map the wardrobe's user-facing category into an engine category."""

    category = _normalise(value)
    aliases = {
        "tops": "top",
        "shirts": "top",
        "blouses": "top",
        "bottoms": "bottom",
        "trousers": "bottom",
        "pants": "bottom",
        "shoes": "footwear",
        "accessories": "accessory",
        "jackets": "outerwear",
        "coats": "outerwear",
        "dresses": "dress",
    }
    return aliases.get(category, category)


def colour_group(value: str) -> str:
    colour = _normalise(value)
    for group, names in COLOR_GROUPS.items():
        if any(name in colour for name in names):
            return group
    return "other"


def _colour_matches(preference: str, item_colour: str) -> bool:
    preference = _normalise(preference)
    group = colour_group(item_colour)
    if preference in {"any", "all", ""}:
        return True
    if preference == "monochrome":
        return group == "neutral" or "black" in _normalise(item_colour) or "white" in _normalise(item_colour)
    if preference == "contrast":
        return group in {"warm", "cool"}
    return group == preference


def _item_score(item: dict[str, Any], occasion: str, style: str, colour: str) -> int:
    category = category_key(str(item["category"]))
    score = OCCASION_WEIGHTS.get(occasion, OCCASION_WEIGHTS["everyday"]).get(category, 0)
    score += STYLE_WEIGHTS.get(style, STYLE_WEIGHTS["minimal"]).get(category, 0)
    if _colour_matches(colour, str(item["color"])):
        score += 5
    if colour_group(str(item["color"])) in STYLE_PALETTES.get(style, set()):
        score += 2
    return score


def _explain(items: list[dict[str, Any]], occasion: str, style: str, colour: str) -> str:
    item_summary = ", ".join(f"{item['color']} {item['category'].lower()}" for item in items)
    matching_colours = [str(item["color"]) for item in items if _colour_matches(colour, str(item["color"]))]
    if matching_colours and _normalise(colour) not in {"any", "all", ""}:
        palette_reason = f"The {', '.join(matching_colours)} palette follows your {colour} preference."
    else:
        palette_reason = "The combination keeps the colour story coherent with the pieces in your archive."
    return f"Built from your {item_summary}. {palette_reason} The silhouettes are weighted for {occasion} dressing with a {style} point of view."


def _unique_items(items: Iterable[dict[str, Any] | None]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    seen: set[int] = set()
    for item in items:
        if item is not None and int(item["id"]) not in seen:
            result.append(item)
            seen.add(int(item["id"]))
    return result


def generate_recommendations(
    items: list[dict[str, Any]],
    occasion: str,
    style_preference: str,
    colour_preference: str,
    limit: int = 8,
) -> dict[str, Any]:
    """Generate ranked outfit combinations using only supplied wardrobe rows."""

    occasion = _normalise(occasion)
    style_preference = _normalise(style_preference)
    colour_preference = _normalise(colour_preference)
    if not items:
        return {"items_available": 0, "recommendations": [], "message": "Your wardrobe is empty. Add a dress or a top and a bottom in Digital Wardrobe to compose your first look."}

    grouped: dict[str, list[dict[str, Any]]] = {}
    for item in items:
        grouped.setdefault(category_key(str(item["category"])), []).append(item)
    tops = grouped.get("top", [])
    bottoms = grouped.get("bottom", [])
    dresses = grouped.get("dress", [])
    if not (tops and bottoms) and not dresses:
        missing = [label for key, label in (("top", "top"), ("bottom", "bottom")) if not grouped.get(key)]
        return {"items_available": len(items), "recommendations": [], "message": f"Add a dress or a {', and a '.join(missing)} to your Digital Wardrobe before asking for a complete outfit."}

    scored = {
        int(item["id"]): _item_score(item, occasion, style_preference, colour_preference)
        for item in items
    }
    optional = {
        key: sorted(grouped.get(key, []), key=lambda item: scored[int(item["id"])], reverse=True)[:3]
        for key in ("outerwear", "footwear", "accessory")
    }
    combinations: list[dict[str, Any]] = []
    base_combinations = [*product(tops, bottoms), *((dress,) for dress in dresses)]
    for base in base_combinations:
        option_sets = [optional[key] or [None] for key in ("outerwear", "footwear", "accessory")]
        for extras in product(*option_sets):
            outfit_items = _unique_items((*base, *extras))
            item_ids = sorted(int(item["id"]) for item in outfit_items)
            score = sum(scored[item_id] for item_id in item_ids)
            groups = {colour_group(str(item["color"])) for item in outfit_items}
            if colour_preference == "monochrome" and len(groups) == 1:
                score += 3
            if colour_preference == "contrast" and len(groups) > 1:
                score += 3
            combinations.append({
                "item_ids": item_ids,
                "items": outfit_items,
                "score": score,
                "explanation": _explain(outfit_items, occasion, style_preference, colour_preference),
            })

    combinations.sort(key=lambda recommendation: (-recommendation["score"], recommendation["item_ids"]))
    unique: list[dict[str, Any]] = []
    seen: set[tuple[int, ...]] = set()
    for recommendation in combinations:
        signature = tuple(recommendation["item_ids"])
        if signature in seen:
            continue
        seen.add(signature)
        recommendation["title"] = f"{style_preference.title()} {occasion.title()}"
        recommendation["rank"] = len(unique) + 1
        unique.append(recommendation)
        if len(unique) >= limit:
            break
    return {"items_available": len(items), "recommendations": unique, "message": f"{len(unique)} looks composed from your wardrobe."}
