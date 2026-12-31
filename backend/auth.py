"""Accounts, their passwords, and the cookie that keeps someone logged in."""

import hashlib
import secrets
import sqlite3
import threading
import time
from typing import Any

from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error

COOKIE = "__Host-kitchen"
MAX_FAILURES = 6
MAX_REQUESTS = 5  # new accounts asked for from one address, per LOCKOUT_SECONDS
MAX_WAITING = 20  # new accounts waiting for the manager at the same time
LOCKOUT_SECONDS = 15 * 60
_hasher = PasswordHasher()
_lock = threading.Lock()  # one process serves the app
# Checked for names that do not exist, so the answer takes as long as for one that does.
_nobody = _hasher.hash(secrets.token_hex())


class TooMany(Exception):
    pass


class NameTaken(Exception):
    pass


def is_set_up(db: sqlite3.Connection) -> bool:
    return db.execute("SELECT 1 FROM users WHERE manager = 1").fetchone() is not None


def add_user(db: sqlite3.Connection, name: str, password: str, language: str, manager: bool = False) -> int:
    kitchen = db.execute("INSERT INTO kitchens DEFAULT VALUES").lastrowid
    try:
        return db.execute(
            "INSERT INTO users (name, password, language, manager, active, kitchen_id) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            [name, _hasher.hash(password), language, manager, manager, kitchen],
        ).lastrowid
    except sqlite3.IntegrityError:
        db.rollback()
        raise NameTaken from None


def rename(db: sqlite3.Connection, user_id: int, name: str) -> None:
    try:
        db.execute("UPDATE users SET name = ? WHERE id = ?", [name, user_id])
    except sqlite3.IntegrityError:
        db.rollback()
        raise NameTaken from None


def set_password(db: sqlite3.Connection, user_id: int, password: str) -> None:
    """Also ends every session, on this and other devices."""
    db.execute("UPDATE users SET password = ? WHERE id = ?", [_hasher.hash(password), user_id])
    db.execute("DELETE FROM sessions WHERE user_id = ?", [user_id])


def count_attempt(db: sqlite3.Connection, key: str, most: int) -> None:
    now = int(time.time())
    with _lock:
        db.execute("DELETE FROM login_failures WHERE at < ?", [now - LOCKOUT_SECONDS])
        count = db.execute("SELECT count(*) FROM login_failures WHERE ip = ?", [key]).fetchone()[0]
        if count < most:
            db.execute("INSERT INTO login_failures VALUES (?, ?)", [key, now])
        db.commit()
    if count >= most:
        raise TooMany


def check_password(db: sqlite3.Connection, name: str, password: str, ip: str) -> sqlite3.Row | None:
    count_attempt(db, ip, MAX_FAILURES)
    user = db.execute("SELECT * FROM users WHERE name = ?", [name]).fetchone()
    try:
        _hasher.verify(user["password"] if user else _nobody, password)
    except Argon2Error:
        return None
    db.execute("DELETE FROM login_failures WHERE ip = ?", [ip])
    return user


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def open_session(db: sqlite3.Connection, user_id: int, days: int) -> str:
    token = secrets.token_urlsafe(32)
    now = int(time.time())
    db.execute("DELETE FROM sessions WHERE expires_at < ?", [now])
    db.execute("INSERT INTO sessions VALUES (?, ?, ?)", [_hash(token), user_id, now + days * 86400])
    return token


def session_user(db: sqlite3.Connection, token: str | None) -> dict[str, Any] | None:
    if not token:
        return None
    row = db.execute(
        "SELECT u.* FROM sessions s JOIN users u ON u.id = s.user_id "
        "WHERE s.token_hash = ? AND s.expires_at > ? AND u.active = 1",
        [_hash(token), int(time.time())],
    ).fetchone()
    return {k: row[k] for k in row.keys() if k != "password"} if row else None


def close_session(db: sqlite3.Connection, token: str | None) -> None:
    if token:
        db.execute("DELETE FROM sessions WHERE token_hash = ?", [_hash(token)])
