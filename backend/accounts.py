"""What the manager decides about accounts: tokens, and who shares a kitchen.

One recipe that the AI reads costs one token, and so does one receipt. A kitchen is a planning, a
shopping list and an inventory. Everyone starts with one of their own; people who live together
can share one.
"""

import sqlite3
import time
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

_KITCHEN_TABLES = ("batches", "inventory", "shopping_extra", "shopping_ticks")


def period(kind: str, now: datetime) -> tuple[datetime, datetime]:
    """When the current day, week or month began, and when the next one does."""
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if kind == "day":
        return start, start + timedelta(days=1)
    if kind == "week":
        start -= timedelta(days=start.weekday())
        return start, start + timedelta(days=7)
    start = start.replace(day=1)
    return start, (start + timedelta(days=32)).replace(day=1)


def tokens(db: sqlite3.Connection, user: dict[str, Any], zone: str) -> dict[str, Any]:
    start, end = period(user["token_period"], datetime.now(ZoneInfo(zone)))
    used = db.execute(
        "SELECT count(*) FROM token_uses WHERE user_id = ? AND at >= ?", [user["id"], start.timestamp()]
    ).fetchone()[0]
    limit = None if user["manager"] else user["token_limit"]
    return {
        "limit": limit,
        "period": user["token_period"],
        "used": used,
        "left": None if limit is None else max(0, limit - used),
        "refills_on": end.date().isoformat(),
    }


def spend(db: sqlite3.Connection, user: dict[str, Any], zone: str) -> int | None:
    """Takes a token and returns its number, or None when there are none left."""
    start, _ = period(user["token_period"], datetime.now(ZoneInfo(zone)))
    limit = None if user["manager"] else user["token_limit"]
    # Counting and taking in one statement: two imports at once cannot take the same last token.
    cursor = db.execute(
        "INSERT INTO token_uses (user_id, at) SELECT ?, ? WHERE ? IS NULL OR "
        "(SELECT count(*) FROM token_uses WHERE user_id = ? AND at >= ?) < ?",
        [user["id"], int(time.time()), limit, user["id"], start.timestamp(), limit],
    )
    token = cursor.lastrowid if cursor.rowcount else None
    db.commit()
    return token


def give_back(db: sqlite3.Connection, token: int | None) -> None:
    if token:
        db.execute("DELETE FROM token_uses WHERE id = ?", [token])


# --- Kitchens ---------------------------------------------------------------


def _others(db: sqlite3.Connection, user: dict[str, Any]) -> int:
    return db.execute(
        "SELECT count(*) FROM users WHERE kitchen_id = ? AND id <> ?", [user["kitchen_id"], user["id"]]
    ).fetchone()[0]


def share_kitchen(db: sqlite3.Connection, user: dict[str, Any], other: dict[str, Any]) -> None:
    old, new = user["kitchen_id"], other["kitchen_id"]
    if old == new:
        return
    if not _others(db, user):  # nobody stays behind, so everything comes along
        for table in _KITCHEN_TABLES:
            db.execute(f"UPDATE OR IGNORE {table} SET kitchen_id = ? WHERE kitchen_id = ?", [new, old])
        _forget_kitchen(db, old)
    db.execute("UPDATE users SET kitchen_id = ? WHERE id = ?", [new, user["id"]])


def own_kitchen(db: sqlite3.Connection, user: dict[str, Any]) -> None:
    if _others(db, user):
        new = db.execute("INSERT INTO kitchens DEFAULT VALUES").lastrowid
        db.execute("UPDATE users SET kitchen_id = ? WHERE id = ?", [new, user["id"]])


def remove(db: sqlite3.Connection, user: dict[str, Any]) -> None:
    """The recipes someone added stay in everyone's recipes."""
    if not _others(db, user):
        _forget_kitchen(db, user["kitchen_id"])
    db.execute("DELETE FROM users WHERE id = ?", [user["id"]])


def _forget_kitchen(db: sqlite3.Connection, kitchen: int) -> None:
    for table in _KITCHEN_TABLES:
        db.execute(f"DELETE FROM {table} WHERE kitchen_id = ?", [kitchen])
    db.execute("DELETE FROM kitchens WHERE id = ?", [kitchen])
