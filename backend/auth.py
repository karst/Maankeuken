"""One password for the household, and a cookie that keeps you logged in."""

import hashlib
import secrets
import sqlite3
import threading
import time

from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error

from backend.db import get_setting, set_setting

COOKIE = "__Host-kitchen"
MAX_FAILURES = 6
LOCKOUT_SECONDS = 15 * 60
_hasher = PasswordHasher()
_lock = threading.Lock()  # one process serves the app


class TooMany(Exception):
    pass


def is_set_up(db: sqlite3.Connection) -> bool:
    return bool(get_setting(db, "password"))


def set_password(db: sqlite3.Connection, password: str) -> None:
    set_setting(db, "password", _hasher.hash(password))


def check_password(db: sqlite3.Connection, password: str, ip: str) -> bool:
    now = int(time.time())
    with _lock:
        db.execute("DELETE FROM login_failures WHERE at < ?", [now - LOCKOUT_SECONDS])
        count = db.execute("SELECT count(*) FROM login_failures WHERE ip = ?", [ip]).fetchone()[0]
        if count >= MAX_FAILURES:
            db.commit()
            raise TooMany
        db.execute("INSERT INTO login_failures VALUES (?, ?)", [ip, now])
        db.commit()
    try:
        _hasher.verify(get_setting(db, "password"), password)
    except Argon2Error:
        return False
    db.execute("DELETE FROM login_failures WHERE ip = ?", [ip])
    return True


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def open_session(db: sqlite3.Connection, days: int) -> str:
    token = secrets.token_urlsafe(32)
    now = int(time.time())
    db.execute("DELETE FROM sessions WHERE expires_at < ?", [now])
    db.execute("INSERT INTO sessions VALUES (?, ?)", [_hash(token), now + days * 86400])
    return token


def is_logged_in(db: sqlite3.Connection, token: str | None) -> bool:
    if not token:
        return False
    row = db.execute(
        "SELECT 1 FROM sessions WHERE token_hash = ? AND expires_at > ?",
        [_hash(token), int(time.time())],
    ).fetchone()
    return row is not None


def close_session(db: sqlite3.Connection, token: str | None) -> None:
    if token:
        db.execute("DELETE FROM sessions WHERE token_hash = ?", [_hash(token)])
