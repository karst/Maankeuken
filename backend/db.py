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
    # Accounts. What was there belongs to the first one, the manager, who is called "admin" until
    # that is changed in the settings.
    """
    CREATE TABLE kitchens (id INTEGER PRIMARY KEY AUTOINCREMENT);
    CREATE TABLE users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL COLLATE NOCASE UNIQUE,
        password TEXT NOT NULL,
        manager INTEGER NOT NULL DEFAULT 0,
        active INTEGER NOT NULL DEFAULT 0,      -- 0: waits for the manager
        kitchen_id INTEGER NOT NULL,
        language TEXT NOT NULL DEFAULT 'nl',
        fridge_rule TEXT NOT NULL DEFAULT 'nl',
        household INTEGER NOT NULL DEFAULT 2,
        token_limit INTEGER,                    -- NULL: no limit
        token_period TEXT NOT NULL DEFAULT 'month'
            CHECK (token_period IN ('day', 'week', 'month')),
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    );
    INSERT INTO kitchens (id) SELECT 1 FROM settings WHERE key = 'password';
    INSERT INTO users (id, name, password, manager, active, kitchen_id, language, fridge_rule, household)
        SELECT 1, 'admin', value, 1, 1, 1,
            COALESCE((SELECT value FROM settings WHERE key = 'language'), 'nl'),
            COALESCE((SELECT value FROM settings WHERE key = 'fridge_rule'), 'nl'),
            COALESCE((SELECT value FROM settings WHERE key = 'household'), 2)
        FROM settings WHERE key = 'password';
    DELETE FROM settings WHERE key IN ('password', 'fridge_rule', 'household');

    ALTER TABLE sessions RENAME TO old_sessions;
    CREATE TABLE sessions (token_hash TEXT PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, expires_at INTEGER NOT NULL);
    INSERT INTO sessions SELECT token_hash, 1, expires_at FROM old_sessions
        WHERE EXISTS (SELECT 1 FROM users);
    DROP TABLE old_sessions;

    CREATE TABLE token_uses (id INTEGER PRIMARY KEY,
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, at INTEGER NOT NULL);
    CREATE INDEX token_uses_user ON token_uses(user_id, at);

    ALTER TABLE recipes ADD COLUMN added_by INTEGER REFERENCES users(id) ON DELETE SET NULL;
    -- Someone's own version of a recipe that another person added.
    ALTER TABLE recipes ADD COLUMN copy_of INTEGER REFERENCES recipes(id) ON DELETE SET NULL;
    UPDATE recipes SET added_by = (SELECT id FROM users);
    CREATE TABLE book (
        user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        recipe_id INTEGER NOT NULL REFERENCES recipes(id) ON DELETE CASCADE,
        pinned INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (user_id, recipe_id)
    );
    CREATE INDEX book_recipe ON book(recipe_id);
    INSERT INTO book SELECT added_by, id, pinned FROM recipes WHERE added_by IS NOT NULL;
    ALTER TABLE recipes DROP COLUMN pinned;
    ALTER TABLE imports ADD COLUMN user_id INTEGER REFERENCES users(id) ON DELETE CASCADE;

    ALTER TABLE batches ADD COLUMN kitchen_id INTEGER NOT NULL DEFAULT 1;
    ALTER TABLE inventory ADD COLUMN kitchen_id INTEGER NOT NULL DEFAULT 1;
    ALTER TABLE shopping_extra ADD COLUMN kitchen_id INTEGER NOT NULL DEFAULT 1;
    ALTER TABLE shopping_ticks RENAME TO old_ticks;
    CREATE TABLE shopping_ticks (kitchen_id INTEGER NOT NULL, week TEXT NOT NULL, key TEXT NOT NULL,
        PRIMARY KEY (kitchen_id, week, key));
    INSERT INTO shopping_ticks SELECT 1, week, key FROM old_ticks;
    DROP TABLE old_ticks;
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
        if 0 < version < len(MIGRATIONS):  # a copy to go back to, next to the database
            copy = path.with_name(f"{path.stem}-before-version-{version + 1}.db")
            copy.unlink(missing_ok=True)
            db.execute("VACUUM INTO ?", [str(copy)])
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
