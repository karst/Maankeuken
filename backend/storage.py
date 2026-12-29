"""How well a meal keeps: cook it ahead, or only prepare the raw ingredients?

The number of days never comes from the AI. It follows food safety guidance:
- cooked: 2 days in the fridge, 3 months in the freezer (Voedingscentrum, for a fridge of 4 °C);
  the American guidance (foodsafety.gov) allows 3 to 4 days, of which "us" uses 3.
- raw poultry, minced meat and fish: 1 to 2 days, whole cuts of meat 3 to 5 days
  (foodsafety.gov). The shortest is used.
How nice it still is after reheating is an estimate, by the reader of the recipe or by the rules
below.
"""

from typing import Any

from backend.foods import FOODS, find_food

COOKED_DAYS = {"nl": 2, "us": 3}
FREEZER_MONTHS = 3
RAW_DAYS = {
    "poultry": 1, "mince": 1, "fish": 1, "vega": 2, "meat": 3,
    "fragile": 1, "leafy": 2, "fruit": 2, "potato": 1, "veg": 3, "egg": 2, "dairy": 3,
}  # fmt: skip
_ANIMAL = {"poultry", "mince", "fish", "meat"}
_REHEAT_SCORE = {
    "airfryer": 3, "instant_pot": 5, "oven": 4, "stove": 4,
    "microwave": 4, "raw": 1, "deep_fry": 2, "mix": 4,
}  # fmt: skip
_REHEAT_IN = {"airfryer": "airfryer", "oven": "oven", "deep_fry": "airfryer"}
_POOR_IN_FREEZER = {"fragile", "leafy", "potato", "egg"}


def group_of(ingredient: dict[str, Any]) -> str:
    food = FOODS.get(ingredient.get("food", ""))
    return (food or find_food(ingredient["name"])).group


def advise(recipe: dict[str, Any], rule: str = "nl") -> dict[str, Any]:
    category = recipe["category"]
    ingredients = recipe["ingredients"]
    groups = {group_of(i) for i in ingredients}
    prep = recipe.get("prep") or {}
    foods = {i.get("food") or find_food(i["name"]).key for i in ingredients}
    breaded = bool(foods & {"breadcrumbs", "flour", "cornstarch", "fries"})

    score = prep.get("reheat_score") or _score(category, groups, breaded)
    if category == "raw":
        score = 1  # there is nothing to reheat

    # Raw food: the ingredient that spoils first decides.
    limits = [(RAW_DAYS[g], i["name"]) for i in ingredients if (g := group_of(i)) in RAW_DAYS]
    raw_days, raw_limit = min(limits, default=(3, None))

    if score >= 3:
        verdict = "cook_ahead"
    else:
        verdict = "prep_raw" if raw_days >= 1 else "fresh"

    cooked_days = COOKED_DAYS.get(rule, 2)
    reasons = []
    if category == "raw":
        cooked_days = 1
        reasons.append("not_heated")
        if groups & _ANIMAL:  # tartare, sushi: raw meat or fish that is not cooked after
            verdict, cooked_days, raw_days = "fresh", 0, 0
            reasons.append("raw_animal")
    if category in ("deep_fry", "airfryer"):
        reasons.append("loses_crunch")
    if "fish" in groups and category != "raw":
        reasons.append("fish_dries")
    if "pasta" in groups and score >= 3:
        reasons.append("pasta_softens")
    if "rice" in groups:
        reasons.append("cool_rice")
    if "potato" in groups:
        reasons.append("cut_potato_in_water")
    if groups & {"leafy", "fragile"} and category != "raw":
        reasons.append("add_greens_later")
    if groups & _ANIMAL:
        reasons.append("use_by_date")

    freezer = "poor" if category == "raw" or groups & {"fragile"} else "good"
    if freezer == "good" and (groups & _POOR_IN_FREEZER or category in ("deep_fry", "airfryer")):
        freezer = "fair"
    return {
        "verdict": verdict,
        "score": score,
        "estimated_by": "reader" if prep.get("reheat_score") else "rules",
        "cooked_days": cooked_days,
        "raw_days": raw_days,
        "raw_limit": raw_limit,
        "freezer": freezer,
        "freezer_months": 0 if freezer == "poor" else FREEZER_MONTHS,
        # Raw meat freezes well, but not a second time.
        "raw_freezer": bool(groups & (_ANIMAL | {"vega"})) and category != "raw",
        "reheat_in": None if category == "raw" else _REHEAT_IN.get(category, "stove_or_microwave"),
        "reasons": reasons,
        "tip": prep.get("tip", ""),
    }


def _score(category: str, groups: set[str], breaded: bool) -> int:
    score = _REHEAT_SCORE.get(category, 4)
    if category == "airfryer" and breaded:
        score -= 1
    if "fish" in groups:
        score -= 1
    if groups & {"leafy", "fragile"} and score > 3:
        score -= 1
    return max(score, 1)
