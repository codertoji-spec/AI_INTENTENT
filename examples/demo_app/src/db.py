"""User storage in SQLite."""

import os
import secrets
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager

from security import hash_password, verify_password

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY, name TEXT, email TEXT, password TEXT, is_admin INTEGER
);
CREATE TABLE IF NOT EXISTS sessions (token TEXT PRIMARY KEY, user_id INTEGER);
"""


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    """Open the database named by USERS_DB (default: users.db)."""
    connection = sqlite3.connect(os.environ.get("USERS_DB", "users.db"))
    connection.row_factory = sqlite3.Row
    try:
        connection.executescript(SCHEMA)
        yield connection
        connection.commit()
    finally:
        connection.close()


def create_user(name: str, email: str, password: str, is_admin: bool = False) -> int:
    """Store a user and return the id."""
    with connect() as db:
        cursor = db.execute(
            "INSERT INTO users (name, email, password, is_admin) VALUES (?, ?, ?, ?)",
            (name, email, hash_password(password), is_admin),
        )
        return int(cursor.lastrowid or 0)


def get_user(user_id: int) -> sqlite3.Row | None:
    """Return one user, or None."""
    with connect() as db:
        return db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def search_users(text: str) -> list[sqlite3.Row]:
    """Return users whose name contains the text."""
    with connect() as db:
        rows = db.execute("SELECT * FROM users ORDER BY id").fetchall()
    return [row for row in rows if text.casefold() in row["name"].casefold()]


def log_in(user_id: int, password: str) -> str | None:
    """Return a session token, or None if the password is wrong."""
    user = get_user(user_id)
    if user is None or not verify_password(password, user["password"]):
        return None
    token = secrets.token_urlsafe(16)
    with connect() as db:
        db.execute("INSERT INTO sessions VALUES (?, ?)", (token, user_id))
    return token


def is_admin_session(token: str) -> bool:
    """Whether the token belongs to an admin."""
    query = "SELECT is_admin FROM users JOIN sessions ON users.id = user_id WHERE token = ?"
    with connect() as db:
        row = db.execute(query, (token,)).fetchone()
    return bool(row and row["is_admin"])
