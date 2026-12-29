"""SQLite. Each entry in MIGRATIONS runs once; add new ones at the end, never change old ones."""

import json
import sqlite3
from pathlib import Path
from typing import Any

MIGRATIONS = [
    """
    CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
    CREATE TABLE sessions (token_hash TEXT PRIMARY KEY, expires_at INTEGER NOT NULL);
    CREATE TABLE login_failures (ip TEXT NOT NULL, at INTEGER NOT NULL);

    CREATE TABLE recipes (
        id INTEGER PRIMARY KEY,
        title TEXT NOT NULL,
        category TEXT NOT NULL,
        servings INTEGER NOT NULL,
        minutes INTEGER,
        pinned INTEGER NOT NULL DEFAULT 0,
        needs_check INTEGER NOT NULL DEFAULT 0,
        source_url TEXT,
        image TEXT,
        ingredients TEXT NOT NULL,   -- JSON list
        steps TEXT NOT NULL,         -- JSON list
        prep TEXT NOT NULL,          -- JSON: what the reader said about reheating
        notes TEXT NOT NULL DEFAULT '',
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );

    -- One moment of cooking (or raw prepping), which feeds one or more meals.
    CREATE TABLE batches (
        id INTEGER PRIMARY KEY,
        recipe_id INTEGER NOT NULL REFERENCES recipes(id) ON DELETE CASCADE,
        cook_date TEXT NOT NULL,
        mode TEXT NOT NULL CHECK (mode IN ('fresh', 'cooked', 'raw')),
        done_at TEXT
    );
    CREATE TABLE meals (
        id INTEGER PRIMARY KEY,
        batch_id INTEGER NOT NULL REFERENCES batches(id) ON DELETE CASCADE,
        date TEXT NOT NULL,
        servings INTEGER NOT NULL
    );
    CREATE INDEX meals_batch ON meals(batch_id);
    CREATE INDEX batches_date ON batches(cook_date);

    CREATE TABLE inventory (
        id INTEGER PRIMARY KEY,
        name TEXT NOT NULL,
        food TEXT NOT NULL,
        grp TEXT NOT NULL,
        qty REAL NOT NULL,
        unit TEXT NOT NULL CHECK (unit IN ('g', 'ml', 'pcs')),
        updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    CREATE INDEX inventory_food ON inventory(food);

    CREATE TABLE shopping_extra (
        id INTEGER PRIMARY KEY, week TEXT NOT NULL, name TEXT NOT NULL,
        food TEXT NOT NULL, grp TEXT NOT NULL, qty REAL NOT NULL, unit TEXT NOT NULL
    );
    CREATE TABLE shopping_ticks (week TEXT NOT NULL, key TEXT NOT NULL, PRIMARY KEY (week, key));

    CREATE TABLE imports (
        id INTEGER PRIMARY KEY,
        source TEXT NOT NULL,
        status TEXT NOT NULL,        -- working, done, failed
        step TEXT NOT NULL,
        error TEXT,
        recipe_id INTEGER REFERENCES recipes(id) ON DELETE SET NULL,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE receipts_handled (source TEXT NOT NULL, ref TEXT NOT NULL,
        PRIMARY KEY (source, ref));
    """,
]

JSON_COLUMNS = {"ingredients", "steps", "prep"}


def connect(path: Path) -> sqlite3.Connection:
    db = sqlite3.connect(path, check_same_thread=False, timeout=15)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


def migrate(path: Path) -> None:
    db = connect(path)
    try:
        db.execute("PRAGMA journal_mode = WAL")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        for number, script in enumerate(MIGRATIONS[version:], start=version + 1):
            db.executescript(f"BEGIN; {script}; PRAGMA user_version = {number}; COMMIT;")
        # A restart ends whatever was being imported.
        db.execute(
            "UPDATE imports SET status = 'failed', error = 'interrupted' WHERE status = 'working'"
        )
        db.commit()
    finally:
        db.close()


def as_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {k: json.loads(row[k]) if k in JSON_COLUMNS else row[k] for k in row.keys()}


def insert(db: sqlite3.Connection, table: str, values: dict[str, Any]) -> int:
    names = ", ".join(values)
    marks = ", ".join("?" * len(values))
    row = [json.dumps(v, ensure_ascii=False) if k in JSON_COLUMNS else v for k, v in values.items()]
    return db.execute(f"INSERT INTO {table} ({names}) VALUES ({marks})", row).lastrowid


def update(db: sqlite3.Connection, table: str, row_id: int, values: dict[str, Any]) -> int:
    sets = ", ".join(f"{k} = ?" for k in values)
    row = [json.dumps(v, ensure_ascii=False) if k in JSON_COLUMNS else v for k, v in values.items()]
    return db.execute(f"UPDATE {table} SET {sets} WHERE id = ?", [*row, row_id]).rowcount


def get_setting(db: sqlite3.Connection, key: str, default: str = "") -> str:
    row = db.execute("SELECT value FROM settings WHERE key = ?", [key]).fetchone()
    return row[0] if row else default


def set_setting(db: sqlite3.Connection, key: str, value: str) -> None:
    db.execute(
        "INSERT INTO settings VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        [key, value],
    )
