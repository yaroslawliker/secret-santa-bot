"""SQLite storage for Secret Santa sessions and their participants."""
import secrets
import sqlite3
from datetime import datetime, timezone

WAITING = "WAITING"
FINISHED = "FINISHED"
CANCELLED = "CANCELLED"

TOKEN_MIN = 100_000
TOKEN_MAX = 999_999

SCHEMA = """
CREATE TABLE IF NOT EXISTS session (
    id          INTEGER PRIMARY KEY,
    token       TEXT NOT NULL UNIQUE,
    chat_id     INTEGER NOT NULL,
    created_at  TEXT NOT NULL,
    status      TEXT NOT NULL CHECK (status IN ('WAITING', 'FINISHED', 'CANCELLED'))
);

CREATE UNIQUE INDEX IF NOT EXISTS one_waiting_session_per_chat
    ON session(chat_id) WHERE status = 'WAITING';

CREATE TABLE IF NOT EXISTS user (
    id                       INTEGER PRIMARY KEY,
    session_id               INTEGER NOT NULL REFERENCES session(id),
    chat_id                  INTEGER NOT NULL,
    user_id                  INTEGER NOT NULL,
    username                 TEXT NOT NULL,
    language_code            TEXT NOT NULL DEFAULT 'santa',
    secret_santa_for_user_id INTEGER REFERENCES user(id),
    UNIQUE (session_id, user_id)
);
"""


def connect(path: str = "santa.db") -> sqlite3.Connection:
    """Opens the database, enables foreign keys and creates the tables if needed."""
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    init_db(conn)
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    with conn:
        conn.executescript(SCHEMA)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _new_unique_token(conn: sqlite3.Connection) -> str:
    while True:
        token = str(secrets.randbelow(TOKEN_MAX - TOKEN_MIN + 1) + TOKEN_MIN)
        exists = conn.execute("SELECT 1 FROM session WHERE token = ?", (token,)).fetchone()
        if exists is None:
            return token


# --- sessions ---

def create_session(conn: sqlite3.Connection, chat_id: int) -> tuple[int, str] | None:
    """Starts a WAITING session for the chat.

    Returns (session_id, token), or None if the chat already has a WAITING session.
    """
    if find_waiting_session_by_chat(conn, chat_id) is not None:
        return None

    token = _new_unique_token(conn)
    with conn:
        cur = conn.execute(
            "INSERT INTO session (token, chat_id, created_at, status) VALUES (?, ?, ?, ?)",
            (token, chat_id, _now(), WAITING),
        )
    return cur.lastrowid, token


def find_waiting_session_by_chat(conn: sqlite3.Connection, chat_id: int):
    return conn.execute(
        "SELECT * FROM session WHERE chat_id = ? AND status = ?",
        (chat_id, WAITING),
    ).fetchone()


def find_waiting_session_by_token(conn: sqlite3.Connection, token: str):
    return conn.execute(
        "SELECT * FROM session WHERE token = ? AND status = ?",
        (token, WAITING),
    ).fetchone()


def set_session_status(conn: sqlite3.Connection, session_id: int, status: str) -> None:
    with conn:
        conn.execute("UPDATE session SET status = ? WHERE id = ?", (status, session_id))


# --- users ---

def add_user(conn: sqlite3.Connection, session_id: int, chat_id: int,
             user_id: int, username: str) -> int:
    """Adds a participant to a session. Raises sqlite3.IntegrityError if already present."""
    with conn:
        cur = conn.execute(
            "INSERT INTO user (session_id, chat_id, user_id, username) VALUES (?, ?, ?, ?)",
            (session_id, chat_id, user_id, username),
        )
    return cur.lastrowid


def find_waiting_registration(conn: sqlite3.Connection, user_id: int):
    """Returns the participant row for this Telegram user in a WAITING session, or None."""
    return conn.execute(
        """
        SELECT u.* FROM user u
        JOIN session s ON s.id = u.session_id
        WHERE u.user_id = ? AND s.status = ?
        """,
        (user_id, WAITING),
    ).fetchone()


def list_users(conn: sqlite3.Connection, session_id: int) -> list:
    return conn.execute(
        "SELECT * FROM user WHERE session_id = ? ORDER BY id",
        (session_id,),
    ).fetchall()


def rename_user(conn: sqlite3.Connection, row_id: int, username: str) -> None:
    with conn:
        conn.execute("UPDATE user SET username = ? WHERE id = ?", (username, row_id))


def set_language(conn: sqlite3.Connection, row_id: int, language_code: str) -> None:
    with conn:
        conn.execute("UPDATE user SET language_code = ? WHERE id = ?", (language_code, row_id))


def delete_user(conn: sqlite3.Connection, row_id: int) -> None:
    with conn:
        conn.execute("DELETE FROM user WHERE id = ?", (row_id,))


# --- assignment ---

def finish_session(conn: sqlite3.Connection, session_id: int,
                   pairs: list[tuple[int, int]]) -> None:
    """Saves the Santa pairs and marks the session FINISHED, in one transaction.

    pairs: list of (giver_row_id, receiver_row_id).
    """
    with conn:
        for giver_id, receiver_id in pairs:
            conn.execute(
                "UPDATE user SET secret_santa_for_user_id = ? WHERE id = ?",
                (receiver_id, giver_id),
            )
        conn.execute("UPDATE session SET status = ? WHERE id = ?", (FINISHED, session_id))