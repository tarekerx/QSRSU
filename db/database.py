"""SQLite database layer for QSRSU (no ORM)."""

import os
import sqlite3

DB_PATH: str = os.getenv("DB_PATH", "qsrsu.db")

# Whitelist of columns that may be updated via update_question().
_ALLOWED_FIELDS = {
    "telegram_user_id",
    "image_path",
    "question_text",
    "options",
    "correct_answer",
    "explanation",
    "created_at",
}


def _connect() -> sqlite3.Connection:
    """Open a connection with Row factory for dict conversion."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _column_names(conn: sqlite3.Connection) -> set[str]:
    """Return the column names of ``questions``.

    ``PRAGMA table_info`` returns one row per column and the name is at index
    1 (``cid, name, type, notnull, dflt, pk``).
    """
    return {row[1] for row in conn.execute("PRAGMA table_info(questions)")}


def _drop_column(conn: sqlite3.Connection, name: str) -> None:
    """Drop a column from ``questions`` only when it still exists.

    SQLite has no ``DROP COLUMN IF EXISTS``, so the PRAGMA check makes this
    safe to run on every startup. The column must not be indexed; callers
    drop the index first.
    """
    if name in _column_names(conn):
        conn.execute(f"ALTER TABLE questions DROP COLUMN {name}")  # noqa: S608


def init_db() -> None:
    """Create the questions table and upgrade older databases in place."""
    conn = _connect()
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS questions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                telegram_user_id INTEGER NOT NULL,
                image_path TEXT NOT NULL,
                question_text TEXT,
                options TEXT,
                correct_answer TEXT,
                explanation TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )

        # Older databases still carry the retired category columns and their
        # index. Remove them once; a fresh database never has them.
        conn.execute("DROP INDEX IF EXISTS idx_questions_category")
        _drop_column(conn, "subcategory")
        _drop_column(conn, "category")

        # Grading was removed from the product. Drop these columns from older
        # databases so SELECT * cannot bring them back.
        _drop_column(conn, "is_correct")
        _drop_column(conn, "user_answer")

        conn.commit()
    finally:
        conn.close()


def create_question(telegram_user_id: int, image_path: str) -> int:
    """Insert a row; return the new id."""
    conn = _connect()
    try:
        cursor = conn.execute(
            "INSERT INTO questions (telegram_user_id, image_path) VALUES (?, ?)",
            (telegram_user_id, image_path),
        )
        conn.commit()
        return cursor.lastrowid
    finally:
        conn.close()


def update_question(question_id: int, **fields) -> None:
    """Update any given fields of a question by id."""
    if not fields:
        return

    for key in fields:
        if key not in _ALLOWED_FIELDS:
            raise ValueError(f"Invalid field: {key}")

    set_clause = ", ".join(f"{key} = ?" for key in fields)
    values = list(fields.values()) + [question_id]

    conn = _connect()
    try:
        conn.execute(
            f"UPDATE questions SET {set_clause} WHERE id = ?",  # noqa: S608
            values,
        )
        conn.commit()
    finally:
        conn.close()


def get_question(question_id: int):
    """Return the full row as a dict, or None if not found."""
    conn = _connect()
    try:
        cursor = conn.execute(
            "SELECT * FROM questions WHERE id = ?",
            (question_id,),
        )
        row = cursor.fetchone()
        if row is None:
            return None
        return dict(row)
    finally:
        conn.close()


def list_questions() -> list:
    """Return all rows as a list of dicts, newest first."""
    conn = _connect()
    try:
        cursor = conn.execute(
            "SELECT * FROM questions ORDER BY created_at DESC, id DESC"
        )
        rows = cursor.fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def delete_question(question_id: int) -> None:
    """Delete a question by its id (used for rollback if file saving fails)."""
    conn = _connect()
    try:
        conn.execute(
            "DELETE FROM questions WHERE id = ?",
            (question_id,),
        )
        conn.commit()
    finally:
        conn.close()
