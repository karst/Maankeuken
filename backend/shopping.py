"""What to buy for a week: everything the planned recipes need, minus what is in stock."""

import sqlite3
from collections import defaultdict
from datetime import date, timedelta
from typing import Any

from backend.db import as_dict
from backend.foods import AISLE_OF, FOODS, STAPLES, Food, convert, to_base

ENOUGH = 0.95  # 380 g is enough for a recipe with 400 g


def food_of(row: dict[str, Any]) -> Food:
    return FOODS.get(row["food"]) or Food(row["food"], row.get("grp") or row.get("group", "other"))


def week_start(day: date) -> date:
    return day - timedelta(days=day.weekday())


class Need:
    """The total of one food, in one unit."""

    def __init__(self, name: str, food: Food):
        self.name, self.food = name, food
        self.qty, self.unit = 0.0, ""
        self.vague = False  # somewhere without an amount, or in a unit that does not add up
        self.recipes: list[str] = []

    def add(self, amount: tuple[float, str] | None) -> None:
        if amount is None:
            self.vague = True
            return
        qty, unit = amount
        if not self.unit:
            self.unit = unit
        converted = convert(qty, unit, self.unit, self.food)
        if converted is None:
            self.vague = True
        else:
            self.qty += converted


def needs(db: sqlite3.Connection, kitchen: int, start: date, end: date) -> dict[str, Need]:
    """For what is cooked from start up to and including end, and is not done yet."""
    rows = db.execute(
        """SELECT r.*, SUM(m.servings) AS wanted FROM batches b
           JOIN recipes r ON r.id = b.recipe_id JOIN meals m ON m.batch_id = b.id
           WHERE b.kitchen_id = ? AND b.done_at IS NULL AND b.cook_date BETWEEN ? AND ?
           GROUP BY b.id ORDER BY b.cook_date""",
        [kitchen, start.isoformat(), end.isoformat()],
    )
    result: dict[str, Need] = {}
    for row in rows:
        recipe = as_dict(row)
        factor = recipe["wanted"] / recipe["servings"]
        for item in recipe["ingredients"]:
            food = food_of(item)
            if food.key == "water":
                continue
            need = result.setdefault(food.key, Need(item["name"], food))
            need.add(to_base((item["qty"] or 0) * factor, item["unit"], food))
            if recipe["title"] not in need.recipes:
                need.recipes.append(recipe["title"])
    return result


def stock(db: sqlite3.Connection, kitchen: int) -> dict[str, list[dict[str, Any]]]:
    result = defaultdict(list)
    for row in db.execute("SELECT * FROM inventory WHERE kitchen_id = ? AND qty > 0", [kitchen]):
        result[row["food"]].append(dict(row))
    return result


def in_stock(rows: list[dict[str, Any]], unit: str, food: Food) -> float | None:
    """The total in this unit. None when there is some, but in a unit that does not compare."""
    amounts = [convert(r["qty"], r["unit"], unit, food) for r in rows]
    known = [a for a in amounts if a is not None]
    return sum(known) if known or not amounts else None


def shopping_list(db: sqlite3.Connection, kitchen: int, week: date, today: date) -> dict[str, Any]:
    end = week + timedelta(days=6)
    begin = max(week, today)
    wanted = needs(db, kitchen, begin, end) if begin <= end else {}
    # Meals before this week use up stock first.
    earlier = needs(db, kitchen, today, week - timedelta(days=1)) if week > today else {}
    have = stock(db, kitchen)
    here = [kitchen, week.isoformat()]
    ticks = {
        r[0]
        for r in db.execute("SELECT key FROM shopping_ticks WHERE kitchen_id = ? AND week = ?", here)
    }

    items, check, covered = [], [], []
    for key, need in wanted.items():
        food = need.food
        line = {
            "key": key,
            "name": need.name,
            "aisle": AISLE_OF.get(food.group, "other"),
            "qty": 0.0,
            "unit": need.unit or "pcs",
            "need": need.qty,
            "have": 0.0,
            "recipes": need.recipes,
            "ticked": key in ticks,
            "extra_id": None,
        }
        available = in_stock(have.get(key, []), need.unit or "pcs", food)
        if available is not None and key in earlier and earlier[key].unit:
            used = convert(earlier[key].qty, earlier[key].unit, need.unit or "pcs", food)
            available = max(0.0, available - (used or 0))
        line["have"] = available or 0.0
        if not need.qty:  # "salt to taste"
            (covered if key in have else check).append(line)
        elif available is None or (key in STAPLES and key not in have):
            check.append(line)  # some in stock but unclear how much, or a staple
        elif available >= need.qty * ENOUGH:
            covered.append(line)
        else:
            items.append(line | {"qty": need.qty - available})

    for row in db.execute(
        "SELECT * FROM shopping_extra WHERE kitchen_id = ? AND week = ? ORDER BY id", here
    ):
        key = f"extra-{row['id']}"
        items.append(
            {
                "key": key, "name": row["name"], "aisle": AISLE_OF.get(row["grp"], "other"),
                "qty": row["qty"], "unit": row["unit"], "need": row["qty"], "have": 0.0,
                "recipes": [], "ticked": key in ticks, "extra_id": row["id"],
            }  # fmt: skip
        )
    return {"week": week.isoformat(), "items": items, "check": check, "covered": covered}


def add_to_stock(
    db: sqlite3.Connection, kitchen: int, name: str, food: Food, qty: float, unit: str
) -> int:
    """Adds to the row that is there already, when the units fit together."""
    rows = db.execute(
        "SELECT * FROM inventory WHERE kitchen_id = ? AND food = ? ORDER BY unit = ? DESC, id",
        [kitchen, food.key, unit],
    ).fetchall()
    for row in rows:
        converted = convert(qty, unit, row["unit"], food)
        if converted is not None:
            db.execute(
                "UPDATE inventory SET qty = round(qty + ?, 2), updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                [converted, row["id"]],
            )
            return row["id"]
    return db.execute(
        "INSERT INTO inventory (kitchen_id, name, food, grp, qty, unit) VALUES (?, ?, ?, ?, ?, ?)",
        [kitchen, name, food.key, food.group, round(qty, 2), unit],
    ).lastrowid


def leftovers(
    db: sqlite3.Connection, kitchen: int, recipe: dict[str, Any], servings: int
) -> list[dict[str, Any]]:
    """For after cooking: what should be left of each ingredient that is in stock."""
    factor = servings / recipe["servings"]
    have = stock(db, kitchen)
    used: dict[str, Need] = {}
    for item in recipe["ingredients"]:
        food = food_of(item)
        used.setdefault(food.key, Need(item["name"], food)).add(
            to_base((item["qty"] or 0) * factor, item["unit"], food)
        )
    result = []
    for key, need in used.items():
        left_to_use, unit = need.qty, need.unit
        for row in have.get(key, []):
            take = convert(left_to_use, unit, row["unit"], need.food) if left_to_use else 0
            sure = take is not None and not need.vague
            taken = min(row["qty"], take or 0)
            if left_to_use and take:
                left_to_use -= convert(taken, row["unit"], unit, need.food) or 0
            result.append(
                {
                    "id": row["id"], "name": row["name"], "unit": row["unit"], "had": row["qty"],
                    "left": round(row["qty"] - taken, 1), "sure": sure,
                }  # fmt: skip
            )
    return result
